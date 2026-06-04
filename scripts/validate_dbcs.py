from __future__ import annotations

import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DBC_DIR = ROOT / "dbc"
MESSAGE_RE = re.compile(r"^BO_\s+(\d+)\s+(\w+):\s+(\d+)\s+(\w+)")
SIGNAL_RE = re.compile(r"^\s+SG_\s+(\w+)\s*:")


def validate_text() -> tuple[int, int]:
    ids: dict[int, Path] = {}
    message_count = 0
    signal_count = 0
    dbc_files = sorted(DBC_DIR.glob("*.dbc"))

    if len(dbc_files) != 10:
        raise ValueError(f"Expected 10 DBC files, found {len(dbc_files)}")

    for path in dbc_files:
        text = path.read_text(encoding="utf-8")
        for line in text.splitlines():
            message_match = MESSAGE_RE.match(line)
            if message_match:
                frame_id = int(message_match.group(1))
                if frame_id in ids:
                    raise ValueError(
                        f"Duplicate CAN ID 0x{frame_id:X} in {path.name} and {ids[frame_id].name}"
                    )
                ids[frame_id] = path
                message_count += 1
            if SIGNAL_RE.match(line):
                signal_count += 1

    return message_count, signal_count


def validate_with_cantools() -> int | None:
    try:
        import cantools
    except ImportError:
        return None

    message_count = 0
    for path in sorted(DBC_DIR.glob("*.dbc")):
        database = cantools.database.load_file(path)
        message_count += len(database.messages)
    return message_count


def main() -> int:
    try:
        message_count, signal_count = validate_text()
        cantools_count = validate_with_cantools()
    except Exception as exc:
        print(f"DBC validation failed: {exc}", file=sys.stderr)
        return 1

    print(f"DBC files: 10")
    print(f"Messages: {message_count}")
    print(f"Signals: {signal_count}")
    if cantools_count is None:
        print("cantools parse: skipped, cantools is not installed")
    else:
        print(f"cantools parse: ok, {cantools_count} messages")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
