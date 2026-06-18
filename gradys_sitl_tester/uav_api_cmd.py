from __future__ import annotations

import multiprocessing
import signal
import sys
import time
from pathlib import Path

from .config import FleetConfig


def start(config: FleetConfig) -> None:
    from uav_api.run_api import spawn_with_args

    processes: list[multiprocessing.Process] = []

    for i in range(config.count):
        raw_args = [
            "--simulated", "true",
            "--port", str(config.uav_api_port(i)),
            "--sysid", str(config.sysid(i)),
            "--uav_connection", config.mavlink_connection(i),
            "--ardupilot_path", config.ardupilot_path,
            "--location", config.location_for(i),
            "--speedup", str(config.speedup),
        ]
        if config.gs_connection:
            raw_args.append("--gs_connection")
            raw_args.extend(config.gs_connection)
        if config.gradys_gs:
            raw_args.extend(["--gradys_gs", config.gradys_gs])
        drone_script_dir: Path | None = None
        if config.script_dir:
            drone_script_dir = (
                Path(config.script_dir).expanduser() / f"drone_{config.sysid(i)}"
            )
            drone_script_dir.mkdir(parents=True, exist_ok=True)
            raw_args.extend(["--scripts_path", str(drone_script_dir)])
        p = spawn_with_args(raw_args)
        processes.append(p)
        extra = f" scripts={drone_script_dir}" if drone_script_dir else ""
        print(
            f"[sitl-tester] spawned drone {i} uav_api pid={p.pid} "
            f"port={config.uav_api_port(i)} sysid={config.sysid(i)} "
            f"mavlink={config.mavlink_connection(i)}{extra}"
        )

    print("[sitl-tester] Ctrl-C to shut down")

    stopping = False

    def handle_signal(signum, frame):
        nonlocal stopping
        if stopping:
            return
        stopping = True
        print("\n[sitl-tester] shutting down uav_api processes...")
        for p in processes:
            if p.is_alive():
                p.terminate()
        for p in processes:
            p.join(timeout=15)
        for p in processes:
            if p.is_alive():
                print(f"[sitl-tester] force-killing pid {p.pid}")
                p.kill()
                p.join(timeout=5)
        print("[sitl-tester] done.")
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    while True:
        time.sleep(1)
        if all(not p.is_alive() for p in processes):
            print("[sitl-tester] all uav_api processes exited")
            return
