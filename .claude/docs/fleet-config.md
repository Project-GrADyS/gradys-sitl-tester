# Fleet config

`FleetConfig` (in `gradys_sitl_tester/config.py`) is the single source of truth for everything both subcommands need to know about a fleet — count, port bases, GPS origin, SITL settings, and per-drone initial positions. It is persisted to `fleet.toml`, written by `uav-api start` and read by `embedded start`.

## Why `fleet.toml`

The two subcommands run in separate terminals and cannot share Python state. They communicate through this file:

- `uav-api start` loads `fleet.toml` if it exists, merges in CLI overrides (`--count`, `--port`, etc.), and saves the merged result back. The on-disk file is always the latest state.
- `embedded start` refuses to run if `fleet.toml` is missing — it has no other way to learn which ports to bind to or how many drones exist.
- Between runs, hand-edit the file to customise per-drone `initial_position`, change `origin_gps`, or shift port bases. The file is regenerated on every `uav-api start`, so edits made there are preserved only if you do not re-run `uav-api start` with conflicting flags.

## Schema

All fields are top-level keys in `fleet.toml` except `drones`, which is a TOML array-of-tables (`[[drones]]`).

| Field | Type | Default | Meaning |
|---|---|---|---|
| `count` | int | (required) | Number of drones. |
| `origin_gps` | `[lat, lon, alt]` | `[-15.840081, -47.926642, 0.016]` (AbraDF) | GPS origin shared by every drone. Used by `gradys-embedded` to convert cartesian NEU `initial_position` into GPS coordinates. |
| `base_uav_api_port` | int | `8000` | TCP port for drone 0's `uav_api`; drone `i` listens on `base + i`. |
| `base_mavlink_port` | int | `17171` | UDP port for drone 0's SITL ↔ `uav_api` MAVLink link; drone `i` uses `base + i`. |
| `base_embedded_port` | int | `5000` | TCP port for drone 0's `gradys-embedded` data plane (`/message`, or the Zenoh transport); drone `i` uses `base + i`. |
| `base_control_port` | int | `6000` | TCP port for drone 0's `gradys-embedded` control plane (`/protocol/setup`, `/protocol/start`); drone `i` uses `base + i`. This is the port to `curl` to bring a drone up. |
| `base_sysid` | int | `10` | MAVLink sysid for drone 0; drone `i` is `base + i`. |
| `ardupilot_path` | str | `"~/ardupilot"` | Passed to each `uav_api` as `--ardupilot_path`. |
| `sitl_location_list` | list of str | `["AbraDF"]` | SITL named locations (each must be in `~/.config/ardupilot/locations.txt`). Drone `i` (in ascending sysid order) gets entry `i % len(list)`, so a list shorter than `count` cycles. Picked via `FleetConfig.location_for(i)`. For backward compatibility, a legacy scalar `sitl_location` is read as a one-element list if `sitl_location_list` is absent. |
| `speedup` | int | `1` | SITL simulation time multiplier. |
| `gs_connection` | list of `"host:port"` | `[]` | Extra MAVLink addresses the SITL streams telemetry to (e.g. Mission Planner at `127.0.0.1:14550`). Shared by every drone. |
| `gradys_gs` | str | `""` | HTTP `host:port` of the GrADyS Ground Station. Every `uav_api` POSTs telemetry to it. Empty string = disabled. |
| `script_dir` | str | `""` | Parent directory for per-drone mission scripts. When set, `uav_api_cmd.start` creates `<script_dir>/drone_<sysid>/` for each drone and passes it as `--scripts_path` to that drone's `uav_api`. Empty string = unset (each `uav_api` falls back to its own `~/uav_scripts` default, drones share one dir). `~` is expanded. |
| `communication_protocol` | str | `"http"` | Inter-node data-plane transport: `"http"` = HTTP/1.1 over TCP (uvicorn); `"https"` = HTTP/1.1 over TLS (uvicorn); `"http3"` = QUIC/HTTP3 (Hypercorn, requires `gradys-embedded[http3]`); `"zenoh_tcp"` = Eclipse Zenoh pub/sub in peer/p2p mode over TCP; `"zenoh_quic"` = Zenoh pub/sub over QUIC/TLS 1.3 (both require `gradys-embedded[zenoh]`). Fleet-wide — **all drones must agree** (mixed transports can't talk). Passed to every `RunnerConfiguration.communication_protocol`. Unrelated to `uav_api`'s own `--udp`. |
| `auto_scout` | bool | `false` | **Zenoh only.** `false` = explicit peer endpoints from `node_ip_dict` (multicast off); `true` = Zenoh UDP multicast scouting for automatic peer discovery. **No effect for http/https/http3** (accepted but ignored). Passed to every `RunnerConfiguration.auto_scout`. |
| `certfile` | str | `""` | TLS certificate (PEM). Used when `communication_protocol` is `"https"`, `"http3"`, or `"zenoh_quic"`. Empty: for https/http3 each runner auto-generates an ephemeral self-signed cert (peers skip verification); for **`zenoh_quic`** `embedded start` generates **one shared pair** and hands the same paths to every runner (QUIC needs a fleet-wide cert — an ephemeral per-node cert would make peers reject each other). The generated paths are in-memory only and **not** written back to `fleet.toml`. Passed to `RunnerConfiguration.certfile`. |
| `keyfile` | str | `""` | TLS private key (PEM) paired with `certfile`. Empty = auto-generated (shared across the fleet for `zenoh_quic`). Passed to `RunnerConfiguration.keyfile`. |
| `[[drones]]` | array of `DroneSpec` | auto-padded | Per-drone state; see below. |

### `DroneSpec`

| Field | Type | Meaning |
|---|---|---|
| `node_id` | int | Logical node identifier used by `gradys-embedded` (key into `node_ip_dict`). Usually equal to the array index, but doesn't have to be. |
| `initial_position` | `[north, east, up]` | Cartesian NEU offset from `origin_gps`, in metres. `gradys-embedded` converts this to GPS at runtime. |
| `protocol` | str (optional) | Per-drone protocol class as `module.path:ClassName`. When set, this drone runs this protocol regardless of `embedded start --protocol`. When omitted, the drone falls back to `--protocol`. Lets one fleet mix roles (UAV / sensor / ground station). Auto-padded drones get `None`. |

A drone's resolved protocol is `drone.protocol or <--protocol fallback>`. `embedded start` aborts before spawning if any drone resolves to neither (no per-node field **and** no `--protocol`), naming the offending `node_id`s.

## Port allocation

Four parallel sequences, indexed by `i in range(count)`. Methods on `FleetConfig` (`config.py:39-49`):

| Resource | Method | Formula | Default for drone 0 |
|---|---|---|---|
| `uav_api` HTTP | `uav_api_port(i)` | `base_uav_api_port + i` | `8000` |
| SITL ↔ `uav_api` MAVLink | `mavlink_connection(i)` | `f"127.0.0.1:{base_mavlink_port + i}"` | `127.0.0.1:17171` |
| `gradys-embedded` data plane (`/message` / Zenoh) | `embedded_message_port(i)` | `base_embedded_port + i` | `5000` |
| `gradys-embedded` control plane (`/protocol/*`) | `control_api_port(i)` | `base_control_port + i` | `6000` |
| MAVLink sysid | `sysid(i)` | `base_sysid + i` | `10` |

The `+i` offset is fixed. Override the bases by editing `fleet.toml` directly — only `base_uav_api_port` has a CLI flag (`--port`).

## Auto-padding of `drones`

`FleetConfig.__post_init__` (and `regenerate_drones`) pads the `drones` list to length `count`:

```python
DroneSpec(node_id=i, initial_position=(10.0 * i, 0.0, 20.0))
```

Trigger points:

- `FleetConfig(count=3)` with no `drones=` kwarg → padded to 3 specs.
- `FleetConfig.load(...)` from a `fleet.toml` where `[[drones]]` is omitted or shorter than `count`.
- `uav-api start --count N` when the existing `fleet.toml` has a different count: `regenerate_drones()` clears the list and re-pads it (CLI prints `--count=... overrides fleet.toml count=...; regenerating drone list`). **This discards any hand-edits to `initial_position`** for affected indices.

If you want non-default initial positions, edit `fleet.toml` between runs and do not pass `--count` again.

## `node_ip_dict`

`config.node_ip_dict()` produces the directory `gradys-embedded` uses to discover peer drones:

```python
{
    drones[i].node_id: f"127.0.0.1:{base_embedded_port + i}"
    for i in range(count)
}
```

This is passed into every embedded child as `RunnerConfiguration.node_ip_dict`. Each drone knows every other drone's `/message` endpoint, enabling the fire-and-forget HTTP mesh described in `→ /home/fleury/gradys/major_projects/gradys-embedded/.claude/docs/cross-node-communication.md`.

## `gs_connection` vs `gradys_gs`

Two different telemetry sinks, easy to confuse:

| | `gs_connection` | `gradys_gs` |
|---|---|---|
| Protocol | MAVLink (UDP) | HTTP POST |
| Source | SITL itself | `uav_api`'s background coroutine |
| Shape | List of `"host:port"`, shared by every drone | Single `"host:port"`, shared by every drone |
| Typical consumer | Mission Planner, MAVProxy, any MAVLink GCS | `gradys-gs` Django app's `/update-info/` endpoint |
| Per-drone distinction | MAVLink sysid (`base_sysid + i`) | Drone's own IP+port included in POST body |

Mission Planner on one machine can show the whole fleet on a single port — the sysid differentiates the drones.

## `script_dir` vs `uav_api`'s `--scripts_path`

`script_dir` is **our** config field: a single parent path persisted in `fleet.toml`. We never pass `script_dir` itself to `uav_api`. Instead, for each drone `i`, `uav_api_cmd.start` (in `gradys_sitl_tester/uav_api_cmd.py`) creates `<script_dir>/drone_<sysid(i)>` and passes that subdirectory as `--scripts_path <subdir>` to the `i`-th `uav_api`. Drones become script-isolated: a script uploaded to drone `10` lives in `drone_10/` and is invisible to drone `11`.

When `script_dir` is unset, no `--scripts_path` flag is emitted; `uav_api` uses its own `~/uav_scripts` default, and every drone shares that one directory.

## Annotated example

```toml
count = 3
origin_gps = [-15.840081, -47.926642, 0.016]   # lat, lon, altitude (m) — shared origin
base_uav_api_port = 8000                       # → drones on 8000, 8001, 8002
base_mavlink_port = 17171                      # → MAVLink on 17171, 17172, 17173
base_embedded_port = 5000                      # → data plane on 5000, 5001, 5002
base_control_port = 6000                       # → control plane (/protocol/*) on 6000, 6001, 6002
base_sysid = 10                                # → MAVLink sysid 10, 11, 12
ardupilot_path = "~/ardupilot"
sitl_location_list = ["AbraDF"]                # per-drone in ascending-sysid order; cycles if shorter than count
speedup = 1
gs_connection = ["127.0.0.1:14550"]            # Mission Planner listening here
gradys_gs = "127.0.0.1:8000"                   # Django GrADyS GS
script_dir = "/tmp/sitl-scripts"               # → uav_api[i] gets --scripts_path /tmp/sitl-scripts/drone_<10+i>

[[drones]]
node_id = 0
initial_position = [0.0, 0.0, 20.0]            # at origin, 20m up
protocol = "examples.simple.protocol:SimpleUAVProtocol"   # per-node protocol (optional)

[[drones]]
node_id = 1
initial_position = [10.0, 0.0, 20.0]           # 10m north of origin
# no protocol field → falls back to `embedded start --protocol`

[[drones]]
node_id = 2
initial_position = [20.0, 0.0, 20.0]           # 20m north of origin
protocol = "examples.simple.protocol:SimpleGroundStationProtocol"
```

## Cross-project pointers

- `→ /home/fleury/gradys/major_projects/uav_api/args.py` — authoritative source for every flag this tool emits (`--port`, `--sysid`, `--uav_connection`, `--ardupilot_path`, `--location`, `--speedup`, `--gs_connection`, `--gradys_gs`).
- `→ /home/fleury/gradys/major_projects/gradys-embedded/.claude/docs/configuration.md` — how `RunnerConfiguration` (built from this config) is consumed on the embedded side.
- `→ /home/fleury/gradys/major_projects/gradys-sitl-tester/.claude/docs/architecture.md` — process model and signal handling.
