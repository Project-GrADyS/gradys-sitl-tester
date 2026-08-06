"""Tests for the uav_api argv this tool emits.

`uav_api/args.py` is the authoritative schema for these flags; these tests pin
the subset we emit so a drift upstream shows up here. `build_uav_api_args` is
pure, so nothing is spawned and `uav_api` need not be installed to run them.
"""

from __future__ import annotations

from pathlib import Path

from gradys_sitl_tester.config import FleetConfig
from gradys_sitl_tester.uav_api_cmd import build_uav_api_args


def _flag_value(raw_args: list[str], flag: str) -> str:
    return raw_args[raw_args.index(flag) + 1]


def test_ardupilot_path_omitted_by_default() -> None:
    """Unset means uav_api resolves sim_vehicle.py from PATH."""
    raw_args, _ = build_uav_api_args(FleetConfig(count=1), 0)
    assert "--ardupilot_path" not in raw_args


def test_ardupilot_path_emitted_when_set() -> None:
    config = FleetConfig(count=1, ardupilot_path="~/ardupilot")
    raw_args, _ = build_uav_api_args(config, 0)
    assert _flag_value(raw_args, "--ardupilot_path") == "~/ardupilot"


def test_empty_ardupilot_path_is_treated_as_unset() -> None:
    """Guards the falsy-means-unset convention shared with gradys_gs/script_dir."""
    config = FleetConfig(count=1, ardupilot_path="")
    raw_args, _ = build_uav_api_args(config, 0)
    assert "--ardupilot_path" not in raw_args


def test_ardupilot_path_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "fleet.toml"

    FleetConfig(count=1, ardupilot_path="~/ardupilot").save(path)
    assert FleetConfig.load(path).ardupilot_path == "~/ardupilot"

    FleetConfig(count=1).save(path)
    assert 'ardupilot_path = ""' in path.read_text()
    assert FleetConfig.load(path).ardupilot_path is None


def test_legacy_fleet_toml_keeps_explicit_path(tmp_path: Path) -> None:
    """A fleet.toml written before ardupilot_path became optional still works."""
    path = tmp_path / "fleet.toml"
    path.write_text('count = 1\nardupilot_path = "~/ardupilot"\n')
    config = FleetConfig.load(path)
    assert config.ardupilot_path == "~/ardupilot"
    raw_args, _ = build_uav_api_args(config, 0)
    assert _flag_value(raw_args, "--ardupilot_path") == "~/ardupilot"


def test_per_drone_flags_use_base_offsets() -> None:
    config = FleetConfig(count=3)
    for i in range(config.count):
        raw_args, _ = build_uav_api_args(config, i)
        assert _flag_value(raw_args, "--simulated") == "true"
        assert _flag_value(raw_args, "--port") == str(8000 + i)
        assert _flag_value(raw_args, "--sysid") == str(10 + i)
        assert _flag_value(raw_args, "--uav_connection") == f"127.0.0.1:{17171 + i}"
        assert _flag_value(raw_args, "--location") == "AbraDF"
        assert _flag_value(raw_args, "--speedup") == "1"


def test_optional_flags_omitted_when_unset() -> None:
    raw_args, script_dir = build_uav_api_args(FleetConfig(count=1), 0)
    assert "--gs_connection" not in raw_args
    assert "--gradys_gs" not in raw_args
    assert "--scripts_path" not in raw_args
    assert script_dir is None


def test_optional_flags_emitted_when_set(tmp_path: Path) -> None:
    config = FleetConfig(
        count=1,
        gs_connection=["127.0.0.1:14550", "127.0.0.1:14551"],
        gradys_gs="127.0.0.1:8080",
        script_dir=str(tmp_path / "scripts"),
    )
    raw_args, script_dir = build_uav_api_args(config, 0)

    gs_at = raw_args.index("--gs_connection")
    assert raw_args[gs_at + 1 : gs_at + 3] == ["127.0.0.1:14550", "127.0.0.1:14551"]
    assert _flag_value(raw_args, "--gradys_gs") == "127.0.0.1:8080"

    # Per-drone scripts dir is named by sysid, not index, and is not created here.
    assert script_dir == tmp_path / "scripts" / "drone_10"
    assert _flag_value(raw_args, "--scripts_path") == str(script_dir)
    assert not script_dir.exists()


def test_locations_cycle_across_drones() -> None:
    config = FleetConfig(count=3, sitl_location_list=["AbraDF", "CMAC"])
    locations = [
        _flag_value(build_uav_api_args(config, i)[0], "--location")
        for i in range(config.count)
    ]
    assert locations == ["AbraDF", "CMAC", "AbraDF"]
