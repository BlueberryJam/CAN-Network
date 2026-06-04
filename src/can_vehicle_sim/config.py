from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .paths import resource_path


@dataclass(frozen=True)
class CanNetworkConfig:
    name: str = "CAN1"
    channel: int = 0
    bitrate: int = 500000
    fd: bool = False
    data_bitrate: int | None = None
    bitrate_switch: bool = True


@dataclass(frozen=True)
class CanConfig:
    interface: str = "kvaser"
    networks: tuple[CanNetworkConfig, ...] = (CanNetworkConfig(),)

    def network(self, name: str) -> CanNetworkConfig:
        for network in self.networks:
            if network.name == name:
                return network
        raise KeyError(f"Unknown CAN network {name!r}")


@dataclass(frozen=True)
class SimulationConfig:
    scenario: str = "urban"
    seed: int = 42
    status_interval_s: float = 1.0
    dry_run: bool = False


@dataclass(frozen=True)
class DbcFileConfig:
    file: str
    network: str


@dataclass(frozen=True)
class AppConfig:
    can: CanConfig
    simulation: SimulationConfig
    dbc_directory: Path
    dbc_files: tuple[DbcFileConfig, ...]


def load_config(path: Path | None = None) -> AppConfig:
    config_path = Path(path) if path is not None else resource_path("config", "sim.yaml")
    with config_path.open("r", encoding="utf-8") as handle:
        raw: dict[str, Any] = yaml.safe_load(handle) or {}

    can_raw = raw.get("can", {})
    sim_raw = raw.get("simulation", {})
    dbc_raw = raw.get("dbc", {})
    interface = str(can_raw.get("interface", "kvaser"))

    return AppConfig(
        can=CanConfig(interface=interface, networks=_load_can_networks(can_raw)),
        simulation=SimulationConfig(
            scenario=str(sim_raw.get("scenario", "urban")),
            seed=int(sim_raw.get("seed", 42)),
            status_interval_s=float(sim_raw.get("status_interval_s", 1.0)),
            dry_run=bool(sim_raw.get("dry_run", False)),
        ),
        dbc_directory=resource_path(str(dbc_raw.get("directory", "dbc"))),
        dbc_files=_load_dbc_files(dbc_raw.get("files", ())),
    )


def _load_can_networks(can_raw: dict[str, Any]) -> tuple[CanNetworkConfig, ...]:
    networks_raw = can_raw.get("networks")
    if not isinstance(networks_raw, dict):
        return (
            CanNetworkConfig(
                name="CAN1",
                channel=int(can_raw.get("channel", 0)),
                bitrate=int(can_raw.get("bitrate", 500000)),
            ),
        )

    networks: list[CanNetworkConfig] = []
    for name, network_raw in networks_raw.items():
        if not isinstance(network_raw, dict):
            raise ValueError(f"CAN network {name!r} must be a mapping")
        data_bitrate = network_raw.get("data_bitrate")
        networks.append(
            CanNetworkConfig(
                name=str(name),
                channel=int(network_raw.get("channel", 0)),
                bitrate=int(network_raw.get("bitrate", 500000)),
                fd=bool(network_raw.get("fd", False)),
                data_bitrate=int(data_bitrate) if data_bitrate is not None else None,
                bitrate_switch=bool(network_raw.get("bitrate_switch", True)),
            )
        )
    return tuple(networks)


def _load_dbc_files(files_raw: Any) -> tuple[DbcFileConfig, ...]:
    files: list[DbcFileConfig] = []
    for item in files_raw:
        if isinstance(item, str):
            files.append(DbcFileConfig(file=item, network=_network_from_filename(item)))
            continue
        if isinstance(item, dict):
            file_name = str(item["file"])
            files.append(
                DbcFileConfig(
                    file=file_name,
                    network=str(item.get("network", _network_from_filename(file_name))),
                )
            )
            continue
        raise ValueError(f"DBC file entry must be a string or mapping, got {item!r}")
    return tuple(files)


def _network_from_filename(file_name: str) -> str:
    stem = Path(file_name).stem
    if stem.endswith("_CAN2"):
        return "CAN2"
    return "CAN1"
