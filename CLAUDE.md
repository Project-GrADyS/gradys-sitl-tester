# gradys-sitl-tester

CLI that launches a simulated GrADyS fleet on one workstation: N `uav_api` processes (each with its own ArduPilot SITL) and N `gradys-embedded` protocol runners wired into them.

It is a thin orchestrator, not a test harness. It has **no** assertions, metrics, or fleet-querying surface — it only starts processes, captures their logs, and tears them down cleanly. If you want behavioural assertions, use the simulator (`gradys-sim-nextgen`) or write them yourself on top of the running fleet.

> Full user-facing installation and CLI reference live in [`README.md`](README.md). This file is for orientation inside the repo.

## The two commands

The tool has two independent subcommands. They communicate through a `fleet.toml` file in the working directory: `uav-api start` writes it, `embedded start` reads it.

```bash
# Terminal 1 — spawn 3 SITLs + 3 uav_api processes
gradys-sitl-tester uav-api start --count 3

# Terminal 2 — spawn 3 embedded runners against them
gradys-sitl-tester embedded start --protocol examples.simple.protocol:SimpleUAVProtocol
```

Ctrl-C in each terminal tears that half down cleanly.

### `uav-api start`

| Flag | Default | Meaning |
|---|---|---|
| `--count N` | `1` (or value in fleet.toml) | Number of drones |
| `--config PATH` | `fleet.toml` | Path to the shared config |
| `--port N` | `8000` | Base TCP port for `uav_api` instances; drone `i` listens on `N+i`. Persisted to `fleet.toml` as `base_uav_api_port`. |
| `--ardupilot-path PATH` | unset | Passed to each `uav_api` as `--ardupilot_path`. When unset the flag is omitted entirely and `uav_api` resolves `sim_vehicle.py` from `PATH`. Pass `""` to clear a value persisted in `fleet.toml`. |
| `--location_list LOC ...` | `["AbraDF"]` | SITL named locations, assigned to drones in ascending-sysid order. Cycles if shorter than `--count`. |
| `--speedup N` | `1` | SITL speedup factor |
| `--gs_connection ADDR...` | `[]` | Extra MAVLink `host:port` addresses to stream SITL telemetry to (e.g. Mission Planner). Space-separated list; every drone streams to the same addresses. |
| `--gradys_gs ADDR` | unset | GrADyS Ground Station HTTP address (e.g. `127.0.0.1:8000`). Every `uav_api` POSTs telemetry to this address. Pass `""` to clear a value persisted in `fleet.toml`. |
| `--script_dir PATH` | unset | Parent directory for per-drone mission scripts. When set, drone `i` gets `<PATH>/drone_<sysid>` created and passed to its `uav_api` as `--scripts_path`. When unset, each `uav_api` falls back to its own `~/uav_scripts`. |

Drone `i` is launched with: `--port {8000+i} --sysid {10+i} --uav_connection 127.0.0.1:{17171+i}` plus the shared flags above. Those offsets are fixed; override them by editing `fleet.toml` directly.

`--gs_connection` is shared across all drones — each SITL streams to the same GCS addresses. Mission Planner distinguishes drones by MAVLink `sysid` on a shared port, so one listener at `127.0.0.1:14550` can show the whole fleet.

Each `uav_api` is spawned via `uav_api.run_api.spawn_with_args()` — its stdout/stderr inherit the terminal where `gradys-sitl-tester` runs. SITL teardown is handled by `uav_api`'s own lifespan shutdown hook (it tags SITL with `UAV_SITL_TAG=SITL_ID_<sysid>` and kills the subtree on SIGTERM), so no extra cleanup lives in this tool.

### `embedded start`

| Flag | Default | Meaning |
|---|---|---|
| `--protocol MOD:CLS` | optional | Fallback protocol, e.g. `examples.simple.protocol:SimpleUAVProtocol`. Used for any drone without its own `protocol` field in `fleet.toml`. |
| `--config PATH` | `fleet.toml` | Path written by `uav-api start` |
| `--log-dir PATH` | `logs` | Per-run log directory |

It refuses to run if `fleet.toml` is missing — there'd be nothing to connect to. Count and ports come from the file, not the command line.

**Per-node protocols.** Each `[[drones]]` entry may carry an optional `protocol = "module.path:ClassName"` field. A drone's resolved protocol is `drone.protocol or <--protocol fallback>`, so a single fleet can mix roles (UAV / sensor / ground station) without a dispatcher. `--protocol` is required only when at least one drone lacks its own `protocol` field; `embedded start` aborts before spawning anything if any drone resolves to neither, naming the offending `node_id`s. See [`.claude/docs/fleet-config.md`](.claude/docs/fleet-config.md#dronespec).

Protocol classes are resolved relative to the directory where you ran the command: each child process prepends the parent's `os.getcwd()` to its `sys.path` before importing, matching the `python -m module.path` rule. So `cd /path/to/gradys-embedded && gradys-sitl-tester embedded start --protocol examples.simple.protocol:SimpleUAVProtocol` works without setting `PYTHONPATH`. Installed packages on the environment's `sys.path` also work unchanged.

## fleet.toml

Written by `uav-api start`, read by `embedded start`. Hand-edit between runs to customise per-drone initial positions, change the origin, or pick non-default port bases. See [`.claude/docs/fleet-config.md`](.claude/docs/fleet-config.md) for the full schema, port-allocation formulas, and `DroneSpec` auto-padding semantics.

## Architecture

One OS process per drone for `uav_api` and one for the embedded runner — `2N` processes for `N` drones. Both subcommands share a SIGINT/SIGTERM handler: `terminate()` → 15s join → force-`kill()`. SITL teardown is delegated to `uav_api`'s lifespan hook (it tags SITL with `UAV_SITL_TAG=SITL_ID_<sysid>` and kills the subtree). See [`.claude/docs/architecture.md`](.claude/docs/architecture.md) for the full spawn flow, signal handling, and process diagram.

## Files

| Path | Purpose |
|---|---|
| `gradys_sitl_tester/cli.py` | argparse dispatcher; the `gradys-sitl-tester` entry point |
| `gradys_sitl_tester/config.py` | `FleetConfig`, `DroneSpec`, TOML read/write |
| `gradys_sitl_tester/uav_api_cmd.py` | `uav-api start` — spawns `uav_api.run_api.spawn_with_args` in child processes |
| `gradys_sitl_tester/embedded_cmd.py` | `embedded start` — spawns `subprocess_entry.run_runner` in child processes |
| `gradys_sitl_tester/subprocess_entry.py` | child-process helper: imports protocol class, builds `RunnerConfiguration`, calls `EmbeddedRunner.start_api()` (drone idles in its API until something POSTs `/protocol/setup` then `/protocol/start`) |

## Cross-project pointers

- `→ /home/fleury/gradys/major_projects/uav_api/` — we spawn `uav_api.run_api.spawn_with_args`. The argument schema (`uav_api/args.py`) is the authoritative source for every flag this tool emits.
- `→ /home/fleury/gradys/major_projects/gradys-embedded/` — we instantiate `EmbeddedRunner` with a `RunnerConfiguration`. When that dataclass changes, `subprocess_entry.run_runner` must be updated to match.
- `→ /home/fleury/gradys/major_projects/CLAUDE.md` — overall project index; this project is listed there as "spin up a simulated fleet".

## When to open which doc

Each `.claude/docs/*.md` is scoped tightly. Open only the ones that match your task.

- `→ .claude/docs/architecture.md` — process model, two-subcommand split, spawn flows, signal handling, SITL teardown delegation. Open when changing how processes are spawned, the signal protocol, or log redirection.
- `→ .claude/docs/fleet-config.md` — `FleetConfig` schema, port allocation formulas, `DroneSpec` auto-padding, `node_ip_dict`, `gs_connection` vs `gradys_gs`. Open when adding a config field, changing port semantics, or touching `config.py`.
- `→ .claude/docs/cross-project-integration.md` — exact flags emitted to `uav_api.run_api.spawn_with_args`, `RunnerConfiguration` fields we set, protocol resolution rule. Open when `uav_api/args.py` or `RunnerConfiguration` changes, or when explaining what this tool deliberately does NOT do.

## Install

`uav_api` and `gradys_embedded` are sibling projects; install all three editable from the `major_projects/` directory:

```bash
pip install -e uav_api -e gradys-embedded -e gradys-sitl-tester
```

Also requires ArduPilot built locally — either with `Tools/autotest` on `PATH` (the default; `which sim_vehicle.py` must resolve) or pointed at explicitly with `--ardupilot-path` — plus `xterm` (SITL launcher) and `tmux` (script execution and the scripts watcher) on `PATH`. All are `uav_api`'s requirements, not ours, but the whole pipeline breaks without them.

## Known limitations

- **Readiness gating is absent.** `embedded start` does not wait for each `uav_api` to report `/telemetry/general`. With the new `EmbeddedRunner.start_api()` entrypoint, the drone process now stays up regardless — but `POST /protocol/setup` will return 500 if `uav_api` is not yet reachable (arm/takeoff HTTP calls fail). Wait for the SITL xterms to settle before driving setup.
- **No automatic arm/takeoff.** `subprocess_entry.run_runner` only calls `start_api()`; the drone idles in its FastAPI surface until an external client POSTs `/protocol/setup` then `/protocol/start` on each drone's `node_ip_dict[node_id]` port. There is no orchestrator in this project that does that — script it (e.g. `for port in 5000 5001; do curl -X POST http://localhost:$port/protocol/setup; done`) or add one.
- **No one-shot `run`.** The two commands are deliberately separate. If you want both in one terminal, script it: `gradys-sitl-tester uav-api start & sleep 30 && gradys-sitl-tester embedded start --protocol ...`.
- **Single host only.** No multi-machine orchestration, no fault injection, no log tailing.
- **`xterm` is mandatory** because `uav_api`'s SITL launcher uses it. No headless mode yet.
