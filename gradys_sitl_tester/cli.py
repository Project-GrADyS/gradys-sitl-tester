from __future__ import annotations

import argparse
from pathlib import Path

from . import embedded_cmd, uav_api_cmd
from .config import FleetConfig


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="gradys-sitl-tester",
        description="Launch N uav_api+SITL instances and N gradys-embedded runners.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    uav_api_parser = subparsers.add_parser(
        "uav-api", help="Manage uav_api + SITL instances"
    )
    uav_api_sub = uav_api_parser.add_subparsers(dest="action", required=True)
    uav_api_start = uav_api_sub.add_parser(
        "start", help="Start N uav_api instances (each with its own SITL)"
    )
    uav_api_start.add_argument("--count", type=int, default=None)
    uav_api_start.add_argument("--config", type=Path, default=Path("fleet.toml"))
    uav_api_start.add_argument(
        "--port",
        type=int,
        default=None,
        help="Base TCP port for uav_api instances; drone i listens on base+i. "
        "Default 8000.",
    )
    uav_api_start.add_argument(
        "--ardupilot-path",
        default=None,
        metavar="PATH",
        help="Local ArduPilot repository, passed to each uav_api as "
        "--ardupilot_path. When unset, uav_api resolves sim_vehicle.py from the "
        "PATH environment variable instead. Pass an empty string to clear a value "
        "persisted in fleet.toml.",
    )
    uav_api_start.add_argument(
        "--location_list",
        nargs="+",
        default=None,
        metavar="LOC",
        help="SITL named location(s). Assigned to drones in ascending sysid "
        "order; cycles if shorter than --count. Default ['AbraDF'].",
    )
    uav_api_start.add_argument("--speedup", type=int, default=None)
    uav_api_start.add_argument(
        "--gs_connection",
        nargs="*",
        default=None,
        metavar="ADDR",
        help="MAVLink addresses (e.g. 127.0.0.1:14550) to stream SITL telemetry to. "
        "Every drone streams to the same addresses; distinguish drones by sysid.",
    )
    uav_api_start.add_argument(
        "--gradys_gs",
        default=None,
        metavar="ADDR",
        help="Address (host:port) of the GrADyS ground station. Every uav_api "
        "will POST telemetry to this address. Pass an empty string to clear.",
    )
    uav_api_start.add_argument(
        "--script_dir",
        default=None,
        metavar="PATH",
        help="Parent directory under which a `drone_<sysid>/` subdirectory is "
        "created for each drone and passed to uav_api as --scripts_path. "
        "When unset, uav_api uses its own default (~/uav_scripts). "
        "Pass an empty string to clear a value persisted in fleet.toml.",
    )

    embedded_parser = subparsers.add_parser(
        "embedded", help="Manage gradys-embedded protocol runners"
    )
    embedded_sub = embedded_parser.add_subparsers(dest="action", required=True)
    embedded_start = embedded_sub.add_parser(
        "start", help="Start N embedded runners bound to the fleet's uav_apis"
    )
    embedded_start.add_argument(
        "--protocol",
        default=None,
        help="Fallback protocol class, as 'module.path:ClassName' "
        "(e.g. 'examples.simple.protocol:SimpleUAVProtocol'). Used for any drone "
        "whose [[drones]] entry in fleet.toml has no `protocol` field of its own. "
        "Required only if at least one drone lacks a per-node protocol.",
    )
    embedded_start.add_argument("--config", type=Path, default=Path("fleet.toml"))
    embedded_start.add_argument("--log-dir", type=Path, default=Path("logs"))

    args = parser.parse_args(argv)

    if args.command == "uav-api" and args.action == "start":
        return _run_uav_api_start(args)
    if args.command == "embedded" and args.action == "start":
        return _run_embedded_start(args)

    parser.print_help()
    return 1


def _run_uav_api_start(args: argparse.Namespace) -> int:
    config_path: Path = args.config

    if config_path.exists():
        config = FleetConfig.load(config_path)
        if args.count is not None and args.count != config.count:
            print(
                f"[sitl-tester] --count={args.count} overrides fleet.toml count="
                f"{config.count}; regenerating drone list"
            )
            config.count = args.count
            config.regenerate_drones()
    else:
        if args.count is None:
            print(
                f"[sitl-tester] {config_path} not found and --count not given; "
                f"defaulting to 1"
            )
        count = args.count if args.count is not None else 1
        config = FleetConfig(count=count)

    if args.port is not None:
        config.base_uav_api_port = args.port
    if args.ardupilot_path is not None:
        config.ardupilot_path = args.ardupilot_path or None
    if args.location_list:
        config.sitl_location_list = args.location_list
    if args.speedup is not None:
        config.speedup = args.speedup
    if args.gs_connection is not None:
        config.gs_connection = args.gs_connection
    if args.gradys_gs is not None:
        config.gradys_gs = args.gradys_gs or None
    if args.script_dir is not None:
        config.script_dir = args.script_dir or None

    config.save(config_path)
    print(f"[sitl-tester] wrote {config_path} (count={config.count})")

    uav_api_cmd.start(config)
    return 0


def _run_embedded_start(args: argparse.Namespace) -> int:
    config_path: Path = args.config
    if not config_path.exists():
        print(
            f"[sitl-tester] error: {config_path} not found. "
            f"Run `gradys-sitl-tester uav-api start` first, "
            f"or write a fleet.toml by hand."
        )
        return 1

    config = FleetConfig.load(config_path)
    print(f"[sitl-tester] loaded {config_path} (count={config.count})")

    embedded_cmd.start(config, args.protocol, args.log_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
