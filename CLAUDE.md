# gradys-sitl-tester

CLI that launches a simulated GrADyS fleet on one workstation: N `uav_api` processes (each with its own ArduPilot SITL) and N `gradys-embedded` protocol runners wired into them.

It is a thin orchestrator, not a test harness. It has **no** assertions, metrics, or fleet-querying surface — it only starts processes, captures their logs, and tears them down cleanly. If you want behavioural assertions, use the simulator (`gradys-sim-nextgen`) or write them yourself on top of the running fleet.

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
| `--ardupilot-path PATH` | `~/ardupilot` | Passed to each `uav_api` |
| `--location NAME` | `AbraDF` | SITL named location |
| `--speedup N` | `1` | SITL speedup factor |
| `--gs-connection ADDR...` | `[]` | Extra MAVLink `host:port` addresses to stream SITL telemetry to (e.g. Mission Planner). Space-separated list; every drone streams to the same addresses. |
| `--gradys-gs ADDR` | unset | GrADyS Ground Station HTTP address (e.g. `127.0.0.1:8000`). Every `uav_api` POSTs telemetry to this address. Pass `""` to clear a value persisted in `fleet.toml`. |

Drone `i` is launched with: `--port {8000+i} --sysid {10+i} --uav_connection 127.0.0.1:{17171+i}` plus the shared flags above. Those offsets are fixed; override them by editing `fleet.toml` directly.

`--gs-connection` is shared across all drones — each SITL streams to the same GCS addresses. Mission Planner distinguishes drones by MAVLink `sysid` on a shared port, so one listener at `127.0.0.1:14550` can show the whole fleet.

Each `uav_api` is spawned via `uav_api.run_api.spawn_with_args()` — its stdout/stderr inherit the terminal where `gradys-sitl-tester` runs. SITL teardown is handled by `uav_api`'s own lifespan shutdown hook (it tags SITL with `UAV_SITL_TAG=SITL_ID_<sysid>` and kills the subtree on SIGTERM), so no extra cleanup lives in this tool.

### `embedded start`

| Flag | Default | Meaning |
|---|---|---|
| `--protocol MOD:CLS` | required | e.g. `examples.simple.protocol:SimpleUAVProtocol` |
| `--config PATH` | `fleet.toml` | Path written by `uav-api start` |
| `--log-dir PATH` | `logs` | Per-run log directory |

It refuses to run if `fleet.toml` is missing — there'd be nothing to connect to. Count and ports come from the file, not the command line.

Protocol classes are resolved relative to the directory where you ran the command: each child process prepends the parent's `os.getcwd()` to its `sys.path` before importing, matching the `python -m module.path` rule. So `cd /path/to/gradys-embedded && gradys-sitl-tester embedded start --protocol examples.simple.protocol:SimpleUAVProtocol` works without setting `PYTHONPATH`. Installed packages on the environment's `sys.path` also work unchanged.

## fleet.toml

Written by `uav-api start`, read by `embedded start`. Hand-edit between runs to customise per-drone initial positions, change the origin, or pick non-default ports.

```toml
count = 3
origin_gps = [-15.840081, -47.926642, 0.016]
base_uav_api_port = 8000
base_mavlink_port = 17171
base_embedded_port = 5000
base_sysid = 10
ardupilot_path = "~/ardupilot"
sitl_location = "AbraDF"
speedup = 1
gs_connection = []
gradys_gs = ""

[[drones]]
node_id = 0
initial_position = [0.0, 0.0, 20.0]

[[drones]]
node_id = 1
initial_position = [10.0, 0.0, 20.0]
# ...
```

If `drones` is omitted or shorter than `count`, it's padded with `initial_position = [10*i, 0, 20]` entries.

## Architecture

One OS process per drone for both `uav_api` and the embedded runner.

- `uav-api start` uses `uav_api.run_api.spawn_with_args()`, which returns a `multiprocessing.Process` running `uvicorn.run()`. Children inherit the parent terminal's stdout/stderr.
- `embedded start` spawns its own children (`spawn` start method) and redirects each child's stdout/stderr to `logs/<run_id>/drone_{i}_embedded.log` before importing the protocol module.

On SIGINT/SIGTERM:
1. Signal each child with `terminate()` (SIGTERM).
2. `join(timeout=15)` each child.
3. Force-`kill()` any that didn't exit.

SITL cleanup is `uav_api`'s responsibility — its lifespan shutdown hook tags SITL with `UAV_SITL_TAG=SITL_ID_<sysid>` and kills the subtree on SIGTERM. We rely on that.

## Files

| Path | Purpose |
|---|---|
| `gradys_sitl_tester/cli.py` | argparse dispatcher; the `gradys-sitl-tester` entry point |
| `gradys_sitl_tester/config.py` | `FleetConfig`, `DroneSpec`, TOML read/write |
| `gradys_sitl_tester/uav_api_cmd.py` | `uav-api start` — spawns `uav_api.run_api.run_with_args` in child processes |
| `gradys_sitl_tester/embedded_cmd.py` | `embedded start` — spawns `subprocess_entry.run_runner` in child processes |
| `gradys_sitl_tester/subprocess_entry.py` | child-process helper: imports protocol class, builds `RunnerConfiguration`, calls `EmbeddedRunner.start_api()` (drone idles in its API until something POSTs `/protocol/setup` then `/protocol/start`) |

## Cross-project pointers

- `→ /home/fleury/gradys/major_projects/uav_api/` — we spawn `uav_api.run_api.run_with_args`. The argument schema (`uav_api/args.py`) is the authoritative source for every flag this tool emits.
- `→ /home/fleury/gradys/major_projects/gradys-embedded/` — we instantiate `EmbeddedRunner` with a `RunnerConfiguration`. When that dataclass changes, `subprocess_entry.run_runner` must be updated to match.
- `→ /home/fleury/gradys/major_projects/CLAUDE.md` — overall project index; this project is listed there as "spin up a simulated fleet".

## Install

`uav_api` and `gradys_embedded` are sibling projects; install all three editable from the `major_projects/` directory:

```bash
pip install -e uav_api -e gradys-embedded -e gradys-sitl-tester
```

Also requires ArduPilot checked out at `~/ardupilot` (or whatever `--ardupilot-path` points to) and `xterm` on `PATH` — both are `uav_api`'s requirements, not ours, but the whole pipeline breaks without them.

## Known limitations

- **Readiness gating is absent.** `embedded start` does not wait for each `uav_api` to report `/telemetry/general`. With the new `EmbeddedRunner.start_api()` entrypoint, the drone process now stays up regardless — but `POST /protocol/setup` will return 500 if `uav_api` is not yet reachable (arm/takeoff HTTP calls fail). Wait for the SITL xterms to settle before driving setup.
- **No automatic arm/takeoff.** `subprocess_entry.run_runner` only calls `start_api()`; the drone idles in its FastAPI surface until an external client POSTs `/protocol/setup` then `/protocol/start` on each drone's `node_ip_dict[node_id]` port. There is no orchestrator in this project that does that — script it (e.g. `for port in 5000 5001; do curl -X POST http://localhost:$port/protocol/setup; done`) or add one.
- **No one-shot `run`.** The two commands are deliberately separate. If you want both in one terminal, script it: `gradys-sitl-tester uav-api start & sleep 30 && gradys-sitl-tester embedded start --protocol ...`.
- **Single host only.** No multi-machine orchestration, no fault injection, no log tailing.
- **`xterm` is mandatory** because `uav_api`'s SITL launcher uses it. No headless mode yet.
