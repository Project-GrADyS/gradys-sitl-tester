from __future__ import annotations

import multiprocessing
import os
import signal
import sys
import time
from datetime import datetime
from pathlib import Path

from .config import FleetConfig


def _embedded_worker(
    node_id: int,
    node_ip_dict: dict[int, str],
    origin_gps: tuple[float, float, float],
    initial_position: tuple[float, float, float],
    uav_api_port: int,
    control_api_port: int,
    protocol_spec: str,
    log_path: str,
    launch_cwd: str,
    communication_protocol: str,
    auto_scout: bool,
    certfile: str | None,
    keyfile: str | None,
) -> None:
    log_file = open(log_path, "w", buffering=1)
    os.dup2(log_file.fileno(), 1)
    os.dup2(log_file.fileno(), 2)

    sys.path.insert(0, launch_cwd)

    from .subprocess_entry import run_runner

    run_runner(
        node_id=node_id,
        node_ip_dict=node_ip_dict,
        origin_gps=origin_gps,
        initial_position=initial_position,
        uav_api_port=uav_api_port,
        control_api_port=control_api_port,
        protocol_spec=protocol_spec,
        communication_protocol=communication_protocol,
        auto_scout=auto_scout,
        certfile=certfile,
        keyfile=keyfile,
    )


def start(config: FleetConfig, protocol_spec: str | None, log_dir: Path) -> None:
    # Resolve a protocol spec for every drone before spawning anything: each
    # drone uses its own `protocol` field if set, else the CLI fallback
    # (`--protocol`). Abort early if any drone has neither.
    drone_specs: list[str] = []
    missing: list[int] = []
    for i in range(config.count):
        spec = config.drones[i].protocol or protocol_spec
        if spec is None:
            missing.append(config.drones[i].node_id)
        drone_specs.append(spec)  # type: ignore[arg-type]
    if missing:
        print(
            f"[sitl-tester] error: no protocol for drone(s) node_id={missing}. "
            f"Set a `protocol` field on those [[drones]] in fleet.toml, "
            f"or pass --protocol as a fallback."
        )
        return

    # zenoh_quic uses QUIC/TLS and verifies peer certs against a shared root CA, so every runner
    # must present the SAME certificate. When none is configured, generate one shared pair here and
    # hand the same paths to all children (in-memory only; not persisted to fleet.toml). zenoh_tcp
    # and the http transports need nothing.
    if config.communication_protocol == "zenoh_quic" and not (config.certfile and config.keyfile):
        from gradys_embedded.communication.certs import generate_self_signed_cert

        config.certfile, config.keyfile = generate_self_signed_cert()
        print(
            f"[sitl-tester] zenoh_quic: generated a shared self-signed cert for the fleet "
            f"(certfile={config.certfile})"
        )

    run_id = datetime.now().strftime("%Y%m%dT%H%M%S")
    run_log_dir = log_dir / run_id
    run_log_dir.mkdir(parents=True, exist_ok=True)
    launch_cwd = os.getcwd()
    print(f"[sitl-tester] logs: {run_log_dir}")
    print(f"[sitl-tester] protocol resolved relative to: {launch_cwd}")

    node_ip_dict = config.node_ip_dict()
    origin_gps = tuple(config.origin_gps)

    ctx = multiprocessing.get_context("spawn")
    processes: list[multiprocessing.Process] = []

    for i in range(config.count):
        drone = config.drones[i]
        log_path = run_log_dir / f"drone_{i}_embedded.log"
        p = ctx.Process(
            target=_embedded_worker,
            args=(
                drone.node_id,
                node_ip_dict,
                origin_gps,
                tuple(drone.initial_position),
                config.uav_api_port(i),
                config.control_api_port(i),
                drone_specs[i],
                str(log_path),
                launch_cwd,
                config.communication_protocol,
                config.auto_scout,
                config.certfile,
                config.keyfile,
            ),
            name=f"embedded_{i}",
        )
        p.start()
        processes.append(p)
        print(
            f"[sitl-tester] spawned drone {i} embedded pid={p.pid} "
            f"node_id={drone.node_id} uav_api_port={config.uav_api_port(i)} "
            f"message_port={config.embedded_message_port(i)} "
            f"control_port={config.control_api_port(i)} "
            f"protocol={drone_specs[i]}"
        )

    print("[sitl-tester] Ctrl-C to shut down")

    stopping = False

    def handle_signal(signum, frame):
        nonlocal stopping
        if stopping:
            return
        stopping = True
        print("\n[sitl-tester] shutting down embedded processes...")
        for p in processes:
            if p.is_alive():
                p.terminate()
        for p in processes:
            p.join(timeout=15)
        for p in processes:
            if p.is_alive():
                print(f"[sitl-tester] force-killing {p.name} (pid {p.pid})")
                p.kill()
                p.join(timeout=5)
        print("[sitl-tester] done.")
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    while True:
        time.sleep(1)
        if all(not p.is_alive() for p in processes):
            print("[sitl-tester] all embedded processes exited")
            return
