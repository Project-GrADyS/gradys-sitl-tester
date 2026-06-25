from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path


DEFAULT_ORIGIN_GPS: tuple[float, float, float] = (-15.840081, -47.926642, 0.016)


@dataclass
class DroneSpec:
    node_id: int
    initial_position: tuple[float, float, float]
    protocol: str | None = None


@dataclass
class FleetConfig:
    count: int
    origin_gps: tuple[float, float, float] = DEFAULT_ORIGIN_GPS
    base_uav_api_port: int = 8000
    base_mavlink_port: int = 17171
    base_embedded_port: int = 5000
    base_control_port: int = 6000
    base_sysid: int = 10
    ardupilot_path: str = "~/ardupilot"
    sitl_location_list: list[str] = field(default_factory=lambda: ["AbraDF"])
    speedup: int = 1
    gs_connection: list[str] = field(default_factory=list)
    gradys_gs: str | None = None
    script_dir: str | None = None
    communication_protocol: str = "http"
    auto_scout: bool = False
    certfile: str | None = None
    keyfile: str | None = None
    drones: list[DroneSpec] = field(default_factory=list)

    def __post_init__(self) -> None:
        while len(self.drones) < self.count:
            i = len(self.drones)
            self.drones.append(
                DroneSpec(node_id=i, initial_position=(10.0 * i, 0.0, 20.0))
            )

    def uav_api_port(self, i: int) -> int:
        return self.base_uav_api_port + i

    def mavlink_connection(self, i: int) -> str:
        return f"127.0.0.1:{self.base_mavlink_port + i}"

    def sysid(self, i: int) -> int:
        return self.base_sysid + i

    def embedded_message_port(self, i: int) -> int:
        return self.base_embedded_port + i

    def control_api_port(self, i: int) -> int:
        return self.base_control_port + i

    def node_ip_dict(self) -> dict[int, str]:
        return {
            self.drones[i].node_id: f"127.0.0.1:{self.embedded_message_port(i)}"
            for i in range(self.count)
        }

    def all_sysids(self) -> set[int]:
        return {self.sysid(i) for i in range(self.count)}

    def location_for(self, i: int) -> str:
        return self.sitl_location_list[i % len(self.sitl_location_list)]

    def regenerate_drones(self) -> None:
        self.drones = []
        self.__post_init__()

    @classmethod
    def load(cls, path: Path) -> "FleetConfig":
        data = tomllib.loads(path.read_text())
        drones_raw = data.pop("drones", [])
        drones = [
            DroneSpec(
                node_id=int(d["node_id"]),
                initial_position=tuple(float(v) for v in d["initial_position"]),
                protocol=(str(d["protocol"]) if d.get("protocol") else None),
            )
            for d in drones_raw
        ]
        origin = data.get("origin_gps", DEFAULT_ORIGIN_GPS)
        if "sitl_location_list" in data:
            sitl_location_list = [str(loc) for loc in data["sitl_location_list"]]
        elif "sitl_location" in data:
            sitl_location_list = [str(data["sitl_location"])]
        else:
            sitl_location_list = ["AbraDF"]
        if not sitl_location_list:
            sitl_location_list = ["AbraDF"]
        return cls(
            count=int(data["count"]),
            origin_gps=tuple(float(v) for v in origin),
            base_uav_api_port=int(data.get("base_uav_api_port", 8000)),
            base_mavlink_port=int(data.get("base_mavlink_port", 17171)),
            base_embedded_port=int(data.get("base_embedded_port", 5000)),
            base_control_port=int(data.get("base_control_port", 6000)),
            base_sysid=int(data.get("base_sysid", 10)),
            ardupilot_path=str(data.get("ardupilot_path", "~/ardupilot")),
            sitl_location_list=sitl_location_list,
            speedup=int(data.get("speedup", 1)),
            gs_connection=[str(a) for a in data.get("gs_connection", [])],
            gradys_gs=(str(data["gradys_gs"]) if data.get("gradys_gs") else None),
            script_dir=(str(data["script_dir"]) if data.get("script_dir") else None),
            communication_protocol=str(data.get("communication_protocol", "http")),
            auto_scout=bool(data.get("auto_scout", False)),
            certfile=(str(data["certfile"]) if data.get("certfile") else None),
            keyfile=(str(data["keyfile"]) if data.get("keyfile") else None),
            drones=drones,
        )

    def save(self, path: Path) -> None:
        gs_items = ", ".join('"' + a + '"' for a in self.gs_connection)
        loc_items = ", ".join('"' + a + '"' for a in self.sitl_location_list)
        lines = [
            f"count = {self.count}",
            f"origin_gps = [{_f(self.origin_gps[0])}, {_f(self.origin_gps[1])}, {_f(self.origin_gps[2])}]",
            f"base_uav_api_port = {self.base_uav_api_port}",
            f"base_mavlink_port = {self.base_mavlink_port}",
            f"base_embedded_port = {self.base_embedded_port}",
            f"base_control_port = {self.base_control_port}",
            f"base_sysid = {self.base_sysid}",
            f'ardupilot_path = "{self.ardupilot_path}"',
            f"sitl_location_list = [{loc_items}]",
            f"speedup = {self.speedup}",
            f"gs_connection = [{gs_items}]",
            f'gradys_gs = "{self.gradys_gs}"' if self.gradys_gs else 'gradys_gs = ""',
            f'script_dir = "{self.script_dir}"' if self.script_dir else 'script_dir = ""',
            f'communication_protocol = "{self.communication_protocol}"',
            f"auto_scout = {str(self.auto_scout).lower()}",
            f'certfile = "{self.certfile}"' if self.certfile else 'certfile = ""',
            f'keyfile = "{self.keyfile}"' if self.keyfile else 'keyfile = ""',
            "",
        ]
        for d in self.drones[: self.count]:
            lines.append("[[drones]]")
            lines.append(f"node_id = {d.node_id}")
            lines.append(
                f"initial_position = [{_f(d.initial_position[0])}, "
                f"{_f(d.initial_position[1])}, {_f(d.initial_position[2])}]"
            )
            if d.protocol:
                lines.append(f'protocol = "{d.protocol}"')
            lines.append("")
        path.write_text("\n".join(lines))


def _f(x: float) -> str:
    s = repr(float(x))
    return s if "." in s or "e" in s or "E" in s else f"{s}.0"
