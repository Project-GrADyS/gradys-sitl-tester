# gradys-sitl-tester

CLI that launches a simulated GrADyS fleet on one workstation: N `uav_api` processes (each with its own ArduPilot SITL) and N `gradys-embedded` protocol runners wired into them.

It is a thin orchestrator, not a test harness — no assertions, no metrics, no fleet-querying surface. It starts processes, captures their logs, and tears them down cleanly. Behavioural assertions belong in the simulator (`gradys-sim-nextgen`) or in scripts you write on top of the running fleet.

## Features

- Spawns N `uav_api` + ArduPilot SITL processes with sequentially allocated ports and MAVLink sysids.
- Spawns N `gradys-embedded` protocol runners, each bound to its own `uav_api` and wired into a shared LAN mesh.
- Single `fleet.toml` file is the contract between the two subcommands — hand-editable between runs.
- Graceful Ctrl-C teardown: `terminate()` → 15s join → force-`kill()`.
- Per-drone embedded logs under `logs/<run_id>/drone_{i}_embedded.log`.
- Optional MAVLink telemetry streaming to Mission Planner (`--gs_connection`) and HTTP telemetry push to the GrADyS Ground Station (`--gradys_gs`).

## Installation

### Prerequisites

- Python 3.11+
- ArduPilot checked out locally and buildable for SITL. See https://ardupilot.org/dev/docs/SITL-setup-landingpage.html
  - By default `uav_api` resolves `sim_vehicle.py` from `PATH`, so ArduPilot's `Tools/autotest` directory must be registered there — check with `which sim_vehicle.py`. ArduPilot's own `install-prereqs-ubuntu.sh` adds it to `~/.bashrc`. If it is not on `PATH` (or you keep several checkouts), point at one explicitly with `--ardupilot-path`.
- `xterm` on `PATH` — `uav_api` uses it to launch SITL.
- `tmux` on `PATH` — `uav_api` uses it to run uploaded mission scripts, and its scripts watcher polls for tmux sessions on every startup.

### Editable install

`uav_api` and `gradys-embedded` are sibling projects in `major_projects/`. Install all three editable from the `major_projects/` directory:

```bash
pip install -e uav_api -e gradys-embedded -e gradys-sitl-tester
```

## Quick start

The tool has two independent subcommands. They communicate through a `fleet.toml` file written in the current working directory by `uav-api start` and read by `embedded start`.

```bash
# Terminal 1 — spawn 3 SITLs + 3 uav_api processes (writes ./fleet.toml)
gradys-sitl-tester uav-api start --count 3

# Terminal 2 — spawn 3 embedded runners against them (reads ./fleet.toml)
gradys-sitl-tester embedded start --protocol examples.simple.protocol:SimpleUAVProtocol
```

Ctrl-C in each terminal tears that half down cleanly.

After both halves are up, the drones idle in their FastAPI surface. There is no automatic arm/takeoff — drive each drone manually:

```bash
# Default ports: drone i listens on 5000+i
for port in 5000 5001 5002; do
  curl -X POST http://localhost:$port/protocol/setup
  curl -X POST http://localhost:$port/protocol/start
done
```

## CLI Reference

### `uav-api start`

| Argument | Default | Description |
|---|---|---|
| `--count N` | `1` if no `fleet.toml`, else value in file | Number of drones. Setting this when `fleet.toml` exists regenerates the `[[drones]]` list. |
| `--config PATH` | `fleet.toml` | Path to the shared config. Loaded if it exists, then overwritten with merged values. |
| `--port N` | `8000` | Base TCP port for `uav_api` instances. Drone `i` listens on `N+i`. Persisted as `base_uav_api_port`. |
| `--ardupilot-path PATH` | unset | Local ArduPilot repository, passed to each `uav_api` as `--ardupilot_path`. When unset the flag is not emitted at all and `uav_api` resolves `sim_vehicle.py` from `PATH`. Pass `""` to clear a value persisted in `fleet.toml`. |
| `--location_list LOC ...` | `["AbraDF"]` | SITL named locations (each must be registered in `~/.config/ardupilot/locations.txt`). Assigned to drones in ascending-sysid order — drone with the lowest sysid gets the first entry, etc. If shorter than `--count`, the list cycles. |
| `--speedup N` | `1` | SITL simulation time multiplier. |
| `--gs_connection ADDR ...` | `[]` | Extra MAVLink `host:port` addresses to stream SITL telemetry to (e.g. `127.0.0.1:14550` for Mission Planner). Space-separated list; every drone streams to the same addresses. |
| `--gradys_gs ADDR` | unset | GrADyS Ground Station HTTP address (e.g. `127.0.0.1:8000`). Every `uav_api` POSTs telemetry to this address. Pass `""` to clear a value persisted in `fleet.toml`. |
| `--script_dir PATH` | unset | Parent directory for per-drone mission scripts. When set, a `drone_<sysid>/` subdirectory is created under it for each drone and passed to that drone's `uav_api` as `--scripts_path`. When unset, each `uav_api` uses its own default (`~/uav_scripts`) — drones share one directory. Pass `""` to clear. |

Drone `i` is launched with: `--port {8000+i} --sysid {10+i} --uav_connection 127.0.0.1:{17171+i}` plus the shared flags above. The `+i` offsets come from `base_uav_api_port`, `base_sysid`, and `base_mavlink_port` in `fleet.toml` — override the bases by editing the file directly (no CLI flag for the non-`uav_api` ones).

`--gs_connection` is shared across all drones — each SITL streams to the same GCS addresses. Mission Planner distinguishes drones by MAVLink `sysid` on a shared port, so one listener at `127.0.0.1:14550` shows the whole fleet.

Each `uav_api` is spawned via `uav_api.run_api.spawn_with_args()`. Its stdout/stderr inherit the terminal where `gradys-sitl-tester` runs. SITL teardown is handled by `uav_api`'s own lifespan shutdown hook (it tags SITL with `UAV_SITL_TAG=SITL_ID_<sysid>` and kills the subtree on SIGTERM).

### `embedded start`

| Argument | Default | Description |
|---|---|---|
| `--protocol MOD:CLS` | *required* | Protocol class as `module.path:ClassName` (e.g. `examples.simple.protocol:SimpleUAVProtocol`). |
| `--config PATH` | `fleet.toml` | Path written by `uav-api start`. The command refuses to run if the file is missing. |
| `--log-dir PATH` | `logs` | Per-run log directory. A timestamped subdirectory `logs/<YYYYMMDDTHHMMSS>/` is created. |

Count, ports, sysids, and per-drone initial positions come from `fleet.toml`, not the command line.

Protocol classes are resolved relative to the directory where you ran the command: each child process prepends the parent's `os.getcwd()` to its `sys.path` before importing. So this works without setting `PYTHONPATH`:

```bash
cd /path/to/gradys-embedded
gradys-sitl-tester embedded start --protocol examples.simple.protocol:SimpleUAVProtocol
```

Installed packages on the environment's `sys.path` also work unchanged.

## `fleet.toml` reference

Written by `uav-api start`, read by `embedded start`. Hand-edit between runs to customise per-drone initial positions, change the origin, or pick non-default port bases.

```toml
count = 3
origin_gps = [-15.840081, -47.926642, 0.016]   # lat, lon, altitude (m); shared by all drones
base_uav_api_port = 8000                       # drone i listens on 8000+i
base_mavlink_port = 17171                      # SITL ↔ uav_api MAVLink on 17171+i
base_embedded_port = 5000                      # gradys-embedded message port on 5000+i
base_sysid = 10                                # MAVLink sysid 10+i
ardupilot_path = ""                            # ArduPilot repo path (empty = resolve sim_vehicle.py from PATH)
sitl_location_list = ["AbraDF"]                # per-drone in ascending-sysid order; cycles if shorter than count
speedup = 1
gs_connection = []                             # MAVLink GCS addresses (shared across drones)
gradys_gs = ""                                 # HTTP address of GrADyS GS (empty = disabled)
script_dir = ""                                # parent dir for per-drone scripts (empty = use uav_api default)

[[drones]]
node_id = 0
initial_position = [0.0, 0.0, 20.0]            # cartesian NEU metres from origin_gps

[[drones]]
node_id = 1
initial_position = [10.0, 0.0, 20.0]

[[drones]]
node_id = 2
initial_position = [20.0, 0.0, 20.0]
```

If `[[drones]]` is omitted or shorter than `count`, missing entries are padded with `node_id = i` and `initial_position = [10*i, 0, 20]`. See [`.claude/docs/fleet-config.md`](.claude/docs/fleet-config.md) for the full field-by-field reference.

## Logs

Each `embedded start` run creates a timestamped subdirectory under `--log-dir`:

```
logs/
  20260526T143012/
    drone_0_embedded.log
    drone_1_embedded.log
    drone_2_embedded.log
```

`uav_api` stdout/stderr inherits the launching terminal — it is not redirected to a file. Use `uav_api`'s own `--log_path` and `--log_console` flags if you need to capture them (override by editing `fleet.toml` is not possible; pass via env or modify `uav_api_cmd.py`). `--log_console` components are `VEHICLE`, `UVICORN`, `GRADYS_GS` and `SCRIPT` — the token was renamed from `API` to `UVICORN` in `uav_api` 0.2.1.

## Known limitations

- **Readiness gating is absent.** `embedded start` does not wait for each `uav_api` to report `/telemetry/general`. The drone process stays up regardless, but `POST /protocol/setup` will return 500 if `uav_api` is not yet reachable. Wait for the SITL xterms to settle before driving setup.
- **No automatic arm/takeoff.** Each drone idles in its FastAPI surface until an external client POSTs `/protocol/setup` then `/protocol/start` on its `node_ip_dict[node_id]` port (default `5000+i`). Script it or add an orchestrator.
- **No one-shot `run`.** The two commands are deliberately separate. For a single-terminal flow, script it:
  ```bash
  gradys-sitl-tester uav-api start --count 3 &
  sleep 30
  gradys-sitl-tester embedded start --protocol my.module:MyProtocol
  ```
- **Single host only.** No multi-machine orchestration, no fault injection, no log tailing.
- **`xterm` is mandatory** because `uav_api`'s SITL launcher uses it. No headless mode yet.

## Related projects

- [`uav_api`](../uav_api/) — HTTP REST API spawning each drone's SITL. Argument schema in `uav_api/args.py` is authoritative for every flag this tool emits.
- [`gradys-embedded`](../gradys-embedded/) — runs `IProtocol` subclasses on real or simulated drones. We instantiate `EmbeddedRunner` here.
- [`gradys-sim-nextgen`](../gradys-sim-nextgen/) — discrete-event simulator that defines the `IProtocol` interface protocols use.
- [`gradys-gs`](../gradys-gs/) — Django mission-control UI. Set `--gradys_gs` to forward telemetry to it.
- [`major_projects/CLAUDE.md`](../CLAUDE.md) — ecosystem index for the projects above.
