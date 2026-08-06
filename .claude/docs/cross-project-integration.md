# Cross-project integration

`gradys-sitl-tester` is a thin wrapper around two sibling-project entry points: `uav_api.run_api.spawn_with_args` and `gradys_embedded.runner.runner.EmbeddedRunner.start_api`. This doc describes the exact API surface we depend on so a change in either sibling is easy to trace back to which file here must follow.

## `uav_api` boundary

**Entry point:** `uav_api.run_api.spawn_with_args(raw_args: list[str]) -> multiprocessing.Process`

**Call site:** `gradys_sitl_tester/uav_api_cmd.py`. The argv itself is built by the pure helper `build_uav_api_args(config, i) -> (raw_args, drone_script_dir)`; `start()` creates the scripts directory and makes one `spawn_with_args` call per drone, which returns a `multiprocessing.Process` running `uvicorn.run()` that this tool then `terminate()`s on Ctrl-C. Keeping the builder pure is what lets `tests/test_uav_api_args.py` pin the emitted flags without spawning anything or importing `uav_api`.

**Flags emitted** (always):

```
--simulated true
--port <int>                     # config.uav_api_port(i)
--sysid <int>                    # config.sysid(i)
--uav_connection 127.0.0.1:<int> # config.mavlink_connection(i)
--location <str>                 # config.location_for(i) = sitl_location_list[i % len]
--speedup <int>                  # config.speedup
```

**Flags emitted conditionally:**

```
--ardupilot_path <str>           # if config.ardupilot_path set (truthy).
                                 # When omitted, uav_api resolves sim_vehicle.py
                                 # from the PATH environment variable — that is
                                 # uav_api's own default since the flag's default
                                 # became None. Never emit an empty string: uav_api
                                 # would join it into a relative
                                 # "Tools/autotest/sim_vehicle.py" and fail.
--gs_connection ADDR [ADDR ...]  # if config.gs_connection non-empty
--gradys_gs ADDR                 # if config.gradys_gs set
--scripts_path <script_dir>/drone_<sysid>  # if config.script_dir set;
                                           # the subdirectory is created by start()
                                           # with mkdir(parents=True, exist_ok=True)
                                           # before spawn
```

**Payloads we do not touch.** `--gradys_gs` only forwards an address. The body uav_api POSTs to `/update-info/` (`lat`/`lng`/`alt`/`ground_speed`/`air_speed`/`heading`/`battery_percent`/`ready_to_arm`/…) is entirely uav_api's contract with the ground station — nothing here reads or reshapes it, so changes to those fields never require work in this repo.

**Authority:** the canonical schema for these flags lives in `uav_api/args.py`. If a flag is renamed or its semantics change there:

1. Update `build_uav_api_args` in `uav_api_cmd.py` to match, and its tests in `tests/test_uav_api_args.py`.
2. Update `.claude/docs/fleet-config.md` "Schema" table if the meaning of a persisted field changed.
3. Update `README.md` "CLI Reference" table if the user-facing surface changed.

The `→ /home/fleury/gradys/major_projects/uav_api/.claude/docs/specification.md` HTTP contract is consumed only indirectly through `gradys-embedded` and is not our concern here.

## `gradys-embedded` boundary

**Entry points:**

- `gradys_embedded.runner.configuration.RunnerConfiguration` — dataclass we instantiate.
- `gradys_embedded.runner.runner.EmbeddedRunner(config, protocol_class).start_api()` — what we ultimately call.

**Call site:** `gradys_sitl_tester/subprocess_entry.py:16-39`.

**Fields we set on `RunnerConfiguration`:**

| Field | Source |
|---|---|
| `node_id` | `DroneSpec.node_id` |
| `node_ip_dict` | `FleetConfig.node_ip_dict()` (full mesh directory) |
| `origin_gps_coordinates` | `FleetConfig.origin_gps` |
| `initial_position` | `DroneSpec.initial_position` (NEU metres) |
| `uav_api_port` | `FleetConfig.uav_api_port(i)` |

If the `RunnerConfiguration` dataclass gains, loses, or renames a field, `subprocess_entry.run_runner` must be updated to match. Pure additions with defaults can be ignored.

**Why `start_api()` and not the higher-level `start()`:** `start_api()` boots only the FastAPI surface and leaves the drone idling — protocol setup and start are driven by external HTTP `POST /protocol/setup` and `/protocol/start`. This is intentional (see "What this tool does NOT do" below).

## Protocol resolution rule

`subprocess_entry.resolve_protocol("module.path:ClassName")` (`subprocess_entry.py:6-13`):

1. Split on the **last** `:` — so module paths containing `:` would break (none in practice).
2. `importlib.import_module(module_path)`.
3. `getattr(module, class_name)`.

The lookup happens in the child process, after `embedded_cmd._embedded_worker` has inserted `launch_cwd` (the parent's `os.getcwd()` at the time of `embedded start`) at the front of `sys.path`. That mirrors `python -m`: a module that resolves from the CWD via `python -m examples.simple.protocol` will also resolve via `--protocol examples.simple.protocol:SimpleUAVProtocol`.

Installed packages on the environment's `sys.path` resolve unchanged — no need to `cd` into them.

## What this tool does NOT do

Deliberate omissions, so consumers know not to look here:

- **No `/protocol/setup` or `/protocol/start` calls.** After both subcommands are up, every drone is idle in its FastAPI surface. Driving it is the caller's responsibility (`curl` script, custom Python orchestrator, or another sibling project).
- **No readiness gating.** `embedded start` does not poll `/telemetry/general` on each `uav_api`; it spawns its children immediately. If a child posts to `uav_api` before SITL has settled, the call returns HTTP 500.
- **No behavioural assertions or metrics.** This is not a test harness — it does not assert on telemetry, mission completion, or message delivery. Write those on top of the running fleet, or use the discrete-event simulator in `gradys-sim-nextgen`.
- **No log tailing or aggregation.** `embedded` logs go to per-drone files; `uav_api` logs inherit the terminal. Combining them is the user's job.

## Cross-project pointers

- `→ /home/fleury/gradys/major_projects/uav_api/CLAUDE.md` — `uav_api` orientation; flag schema lives in `uav_api/args.py`.
- `→ /home/fleury/gradys/major_projects/gradys-embedded/.claude/docs/encapsulator-interface.md` — `EmbeddedProvider` / `RunnerConfiguration` contract on the embedded side.
- `→ /home/fleury/gradys/major_projects/gradys-embedded/.claude/docs/runtime-model.md` — what `start_api()` actually serves and the `/protocol/setup` + `/protocol/start` lifecycle.
- `→ /home/fleury/gradys/major_projects/CLAUDE.md` — ecosystem index showing where this project sits in the pipeline.
