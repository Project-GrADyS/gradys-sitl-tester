from __future__ import annotations

import importlib


def resolve_protocol(spec: str):
    if ":" not in spec:
        raise ValueError(
            f"Protocol spec '{spec}' must be of the form 'module.path:ClassName'"
        )
    module_path, class_name = spec.rsplit(":", 1)
    module = importlib.import_module(module_path)
    return getattr(module, class_name)


def run_runner(
    *,
    node_id: int,
    node_ip_dict: dict[int, str],
    origin_gps: tuple[float, float, float],
    initial_position: tuple[float, float, float],
    uav_api_port: int,
    control_api_port: int,
    protocol_spec: str,
    communication_protocol: str = "http",
    auto_scout: bool = False,
    certfile: str | None = None,
    keyfile: str | None = None,
) -> None:
    from gradys_embedded.runner.runner import EmbeddedRunner
    from gradys_embedded.runner.configuration import RunnerConfiguration

    protocol_class = resolve_protocol(protocol_spec)

    config = RunnerConfiguration(
        node_id=node_id,
        node_ip_dict=dict(node_ip_dict),
        origin_gps_coordinates=tuple(origin_gps),
        initial_position=tuple(initial_position),
        uav_api_port=uav_api_port,
        control_api_port=control_api_port,
        communication_protocol=communication_protocol,
        auto_scout=auto_scout,
        certfile=certfile,
        keyfile=keyfile,
    )

    runner = EmbeddedRunner(config, protocol_class)
    runner.start_api()
