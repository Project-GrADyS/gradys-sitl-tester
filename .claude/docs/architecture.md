# Architecture

`gradys-sitl-tester` is a process spawner with two independent halves. Each half is one OS process per drone: one `uav_api`+SITL process and one `gradys-embedded` runner process, for `2N` processes per fleet of `N` drones.

## Two-subcommand split

The two halves are exposed as separate subcommands (`uav-api start` and `embedded start`), invoked in separate terminals. They share state only via a `fleet.toml` file written by the first and read by the second.

```
  Terminal 1                          Terminal 2
  ─────────────                       ─────────────
  uav-api start  ──writes──► fleet.toml ──reads──► embedded start
       │                                                 │
       ├─ uav_api[0] + SITL[0]                           ├─ embedded[0]
       ├─ uav_api[1] + SITL[1]                           ├─ embedded[1]
       └─ uav_api[2] + SITL[2]                           └─ embedded[2]
```

Why split:

- **Independent terminals**, so each half's stdout/stderr is visible in isolation.
- **Independent teardown** — Ctrl-C in terminal 1 takes down the SITL fleet without touching the embedded runners (useful when iterating on a protocol).
- **`fleet.toml` is the contract**, not the CLI — hand-edit between runs to customise initial positions or port bases without re-typing flags.

## `uav-api start` flow

`gradys_sitl_tester/uav_api_cmd.py`:

1. `cli.py` loads or creates a `FleetConfig`, merges CLI overrides, calls `config.save(config_path)`.
2. For `i in range(config.count)`: call `build_uav_api_args(config, i)` for drone `i`'s argv, create its scripts directory if one was returned, then call `uav_api.run_api.spawn_with_args(raw_args)`. The function returns a `multiprocessing.Process` running `uvicorn.run()`.
3. The spawned processes inherit the parent terminal's stdout/stderr — `uav_api` log lines and the SITL xterm output go straight to the terminal.
4. Register SIGINT/SIGTERM handlers; busy-wait until all children exit.

Argv emitted per drone (see `build_uav_api_args` in `uav_api_cmd.py`):

```
--simulated true
--port {config.uav_api_port(i)}
--sysid {config.sysid(i)}
--uav_connection {config.mavlink_connection(i)}
--location {config.location_for(i)}     # = config.sitl_location_list[i % len]
--speedup {config.speedup}
[--ardupilot_path PATH]         # optional, if config.ardupilot_path set;
                                # omitted → uav_api resolves sim_vehicle.py from PATH
[--gs_connection ADDR ...]      # optional, if config.gs_connection non-empty
[--gradys_gs ADDR]              # optional, if config.gradys_gs set
[--scripts_path DIR]            # optional, if config.script_dir set
```

`build_uav_api_args(config, i) -> (raw_args, drone_script_dir)` is pure — it creates no
directories and spawns nothing, so it is unit-testable without `uav_api` installed
(`tests/test_uav_api_args.py`). `start()` owns the `mkdir` and the spawn.

## `embedded start` flow

`gradys_sitl_tester/embedded_cmd.py`:

1. `cli.py` refuses to run if `fleet.toml` is missing — there is nothing to bind to.
2. Create timestamped log directory `logs/<YYYYMMDDTHHMMSS>/`.
3. Capture `launch_cwd = os.getcwd()` in the parent — children prepend it to `sys.path` so user protocols can be imported by relative module path (matches `python -m`).
4. Use `multiprocessing.get_context("spawn")` (not `fork`) so each child re-imports the protocol module cleanly without inheriting parent state.
5. For each drone, spawn `_embedded_worker`, which:
   - Opens `drone_{i}_embedded.log` and `dup2`'s the file descriptor over fds 1 and 2 (stdout/stderr redirect happens before the protocol module is imported, so import-time prints land in the log).
   - Inserts `launch_cwd` into `sys.path`.
   - Calls `subprocess_entry.run_runner(...)`, which imports the protocol class and calls `EmbeddedRunner(config, protocol_class).start_api()`.
6. Register SIGINT/SIGTERM handlers; busy-wait until all children exit.

## Signal handling

Both subcommands install the same SIGINT/SIGTERM handler (`uav_api_cmd.py:43-60`, `embedded_cmd.py:85-102`):

1. Send `terminate()` (SIGTERM) to every live child.
2. `join(timeout=15)` each child.
3. Force-`kill()` (SIGKILL) any child still alive, with a 5-second join after that.
4. `sys.exit(0)`.

A `stopping` flag prevents the handler from re-entering on a second Ctrl-C.

## SITL teardown delegation

`gradys-sitl-tester` does **not** clean up SITL processes itself. `uav_api`'s lifespan shutdown hook tags every SITL subprocess with the environment variable `UAV_SITL_TAG=SITL_ID_<sysid>` and kills the entire tagged subtree (via `psutil`) on SIGTERM.

Consequence: when `uav-api start` terminates the `uav_api` processes, each `uav_api` brings down its own SITL on its way out. If a `uav_api` is killed with SIGKILL before its lifespan shutdown runs, the tagged SITL subtree leaks — clean up manually with `pkill -f SITL_ID_`.

## Files

| Path | Role |
|---|---|
| `gradys_sitl_tester/cli.py` | argparse dispatcher; `gradys-sitl-tester` entry point |
| `gradys_sitl_tester/config.py` | `FleetConfig`, `DroneSpec`, TOML read/write |
| `gradys_sitl_tester/uav_api_cmd.py` | `uav-api start` — spawns `uav_api.run_api.spawn_with_args` per drone |
| `gradys_sitl_tester/embedded_cmd.py` | `embedded start` — spawns `_embedded_worker` per drone with stdout redirect |
| `gradys_sitl_tester/subprocess_entry.py` | child-side: resolves protocol class, builds `RunnerConfiguration`, calls `EmbeddedRunner.start_api()` |

## Cross-project pointers

- `→ /home/fleury/gradys/major_projects/uav_api/.claude/docs/dev-and-run.md` — how `uav_api` boots SITL, its lifespan hook, the `UAV_SITL_TAG` mechanism.
- `→ /home/fleury/gradys/major_projects/gradys-embedded/.claude/docs/runtime-model.md` — what `EmbeddedRunner.start_api()` actually serves and the `/protocol/setup` + `/protocol/start` lifecycle the drone idles waiting for.
- `→ /home/fleury/gradys/major_projects/gradys-sitl-tester/.claude/docs/cross-project-integration.md` — the exact API surface we depend on in `uav_api` and `gradys-embedded`.
