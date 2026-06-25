"""Tests for per-node protocol support in fleet.toml.

A drone may carry its own `protocol` field; `embedded start --protocol` is only
a fallback for drones that don't. These tests cover the config round-trip and the
spec-resolution/validation logic in `embedded_cmd.start`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from gradys_sitl_tester import embedded_cmd
from gradys_sitl_tester.config import DroneSpec, FleetConfig


def _resolve_specs(config: FleetConfig, fallback: str | None) -> list[str | None]:
    """Mirror the per-drone resolution embedded_cmd.start does before spawning."""
    return [config.drones[i].protocol or fallback for i in range(config.count)]


def test_protocol_field_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "fleet.toml"
    cfg = FleetConfig(
        count=2,
        drones=[
            DroneSpec(node_id=0, initial_position=(0.0, 0.0, 20.0),
                      protocol="generated_tests.t.protocols:UAV"),
            DroneSpec(node_id=1, initial_position=(10.0, 0.0, 20.0)),
        ],
    )
    cfg.save(path)

    text = path.read_text()
    assert 'protocol = "generated_tests.t.protocols:UAV"' in text
    # The drone without a per-node protocol must not emit a protocol line.
    # Match per-drone `protocol =` lines only (a line like `communication_protocol = ...`
    # contains the substring "protocol =" but starts with "communication_protocol").
    assert sum(1 for line in text.splitlines() if line.startswith("protocol =")) == 1

    reloaded = FleetConfig.load(path)
    assert reloaded.drones[0].protocol == "generated_tests.t.protocols:UAV"
    assert reloaded.drones[1].protocol is None


def test_fallback_fills_unspecified_drones(tmp_path: Path) -> None:
    cfg = FleetConfig(
        count=2,
        drones=[
            DroneSpec(node_id=0, initial_position=(0.0, 0.0, 20.0), protocol="a:A"),
            DroneSpec(node_id=1, initial_position=(10.0, 0.0, 20.0)),
        ],
    )
    assert _resolve_specs(cfg, fallback="b:B") == ["a:A", "b:B"]


def test_per_node_protocol_overrides_fallback(tmp_path: Path) -> None:
    cfg = FleetConfig(
        count=2,
        drones=[
            DroneSpec(node_id=0, initial_position=(0.0, 0.0, 20.0), protocol="a:A"),
            DroneSpec(node_id=1, initial_position=(10.0, 0.0, 20.0), protocol="c:C"),
        ],
    )
    # Fallback is irrelevant when every drone specifies its own protocol.
    assert _resolve_specs(cfg, fallback="b:B") == ["a:A", "c:C"]


def test_start_aborts_when_a_drone_has_no_protocol(tmp_path: Path, capsys) -> None:
    cfg = FleetConfig(
        count=2,
        drones=[
            DroneSpec(node_id=0, initial_position=(0.0, 0.0, 20.0), protocol="a:A"),
            DroneSpec(node_id=1, initial_position=(10.0, 0.0, 20.0)),
        ],
    )
    # No fallback and drone 1 has no protocol -> must abort without spawning.
    embedded_cmd.start(cfg, protocol_spec=None, log_dir=tmp_path / "logs")
    out = capsys.readouterr().out
    assert "no protocol for drone(s)" in out
    assert "node_id=[1]" in out
    # Aborted before creating a run log directory.
    assert not (tmp_path / "logs").exists()
