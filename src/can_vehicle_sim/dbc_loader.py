from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .config import DbcFileConfig

try:
    import cantools
except ImportError as exc:  # pragma: no cover - exercised on machines without deps
    raise RuntimeError(
        "cantools is required. Install dependencies with: python -m pip install -r requirements.txt"
    ) from exc


@dataclass(frozen=True)
class LoadedMessage:
    name: str
    network: str
    frame_id: int
    length: int
    cycle_time_ms: int
    message: object


def load_messages(dbc_directory: Path, dbc_files: Iterable[DbcFileConfig]) -> list[LoadedMessage]:
    messages: list[LoadedMessage] = []
    seen_ids: set[tuple[str, int]] = set()

    for dbc_file in dbc_files:
        path = dbc_directory / dbc_file.file
        database = cantools.database.load_file(path)
        for message in database.messages:
            id_key = (dbc_file.network, message.frame_id)
            if id_key in seen_ids:
                raise ValueError(f"Duplicate CAN ID 0x{message.frame_id:X} on {dbc_file.network} in {path}")
            seen_ids.add(id_key)
            cycle_time = int(message.cycle_time or 100)
            messages.append(
                LoadedMessage(
                    name=message.name,
                    network=dbc_file.network,
                    frame_id=message.frame_id,
                    length=message.length,
                    cycle_time_ms=cycle_time,
                    message=message,
                )
            )

    return sorted(messages, key=lambda item: item.frame_id)
