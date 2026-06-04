from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class KvaserChannel:
    channel: int
    device_name: str
    serial: str
    is_virtual: bool

    @property
    def label(self) -> str:
        serial_text = f"serial {self.serial}" if self.serial not in ("", "0") else "virtual"
        return f"Channel {self.channel}: {self.device_name} ({serial_text})"


def detect_kvaser_channels() -> tuple[list[KvaserChannel], str]:
    try:
        import can
    except ImportError:
        return [], "python-can is not installed"

    try:
        configs: list[dict[str, Any]] = can.detect_available_configs(interfaces=["kvaser"])
    except Exception as exc:
        return [], f"Kvaser detection failed: {exc}"

    channels: list[KvaserChannel] = []
    for config in configs:
        device_name = str(config.get("device_name", "Kvaser channel"))
        serial = str(config.get("serial", ""))
        is_virtual = "virtual" in device_name.lower() or serial == "0"
        try:
            channel = int(config["channel"])
        except (KeyError, TypeError, ValueError):
            continue
        channels.append(
            KvaserChannel(
                channel=channel,
                device_name=device_name,
                serial=serial,
                is_virtual=is_virtual,
            )
        )

    channels.sort(key=lambda item: (item.is_virtual, item.channel))
    if not channels:
        return [], "No Kvaser channels detected"
    return channels, f"Detected {len(channels)} Kvaser channel(s)"
