"""zenoh_quic shared-certificate auto-generation in `embedded_cmd.start`.

QUIC verifies peer certs against a shared root CA, so every runner must present the SAME cert.
When none is configured, `start` generates one shared pair and hands identical paths to all
children. These tests capture the spawned child-process args without launching real processes.
"""

from __future__ import annotations

import multiprocessing
from pathlib import Path

import pytest

from gradys_sitl_tester import embedded_cmd
from gradys_sitl_tester.config import DroneSpec, FleetConfig

# Positions of certfile/keyfile in the _embedded_worker args tuple built by embedded_cmd.start.
_CERTFILE_ARG = 11
_KEYFILE_ARG = 12


class _FakeProcess:
    def __init__(self, target, args, name):
        self.args = args
        self.name = name
        self.pid = 0

    def start(self):
        pass

    def is_alive(self):
        return False  # makes start()'s wait loop return immediately

    def terminate(self):
        pass

    def join(self, timeout=None):
        pass

    def kill(self):
        pass


class _FakeCtx:
    def __init__(self):
        self.processes: list[_FakeProcess] = []

    def Process(self, target, args, name):
        proc = _FakeProcess(target, args, name)
        self.processes.append(proc)
        return proc


@pytest.fixture
def fake_ctx(monkeypatch):
    ctx = _FakeCtx()
    monkeypatch.setattr(multiprocessing, "get_context", lambda _method: ctx)
    return ctx


def _cfg(protocol: str, **kw) -> FleetConfig:
    return FleetConfig(
        count=2,
        communication_protocol=protocol,
        drones=[
            DroneSpec(node_id=0, initial_position=(0.0, 0.0, 20.0), protocol="a:A"),
            DroneSpec(node_id=1, initial_position=(10.0, 0.0, 20.0), protocol="b:B"),
        ],
        **kw,
    )


def test_zenoh_quic_generates_one_shared_cert(fake_ctx, tmp_path: Path) -> None:
    cfg = _cfg("zenoh_quic")
    assert cfg.certfile is None and cfg.keyfile is None

    embedded_cmd.start(cfg, protocol_spec=None, log_dir=tmp_path / "logs")

    assert len(fake_ctx.processes) == 2
    certs = {p.args[_CERTFILE_ARG] for p in fake_ctx.processes}
    keys = {p.args[_KEYFILE_ARG] for p in fake_ctx.processes}
    # Exactly one cert/key path, shared by every child, and non-empty.
    assert len(certs) == 1 and next(iter(certs))
    assert len(keys) == 1 and next(iter(keys))
    # And it was recorded back onto the config.
    assert cfg.certfile == next(iter(certs))
    assert cfg.keyfile == next(iter(keys))


def test_zenoh_quic_respects_configured_cert(fake_ctx, tmp_path: Path) -> None:
    cfg = _cfg("zenoh_quic", certfile="/my/cert.pem", keyfile="/my/key.pem")
    embedded_cmd.start(cfg, protocol_spec=None, log_dir=tmp_path / "logs")

    assert {p.args[_CERTFILE_ARG] for p in fake_ctx.processes} == {"/my/cert.pem"}
    assert {p.args[_KEYFILE_ARG] for p in fake_ctx.processes} == {"/my/key.pem"}


def test_zenoh_tcp_does_not_generate_cert(fake_ctx, tmp_path: Path) -> None:
    cfg = _cfg("zenoh_tcp")
    embedded_cmd.start(cfg, protocol_spec=None, log_dir=tmp_path / "logs")

    assert cfg.certfile is None and cfg.keyfile is None
    assert {p.args[_CERTFILE_ARG] for p in fake_ctx.processes} == {None}
