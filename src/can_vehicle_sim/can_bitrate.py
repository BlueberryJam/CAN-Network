from __future__ import annotations

import time
from dataclasses import dataclass

from can_vehicle_sim.bus_monitor import CanBusMonitor

# Standard bitrates only — exotic rates fail on many Kvaser drivers.
AUTODETECT_CANDIDATES_BPS: tuple[int, ...] = (
    250_000,
    500_000,
    125_000,
    1_000_000,
    100_000,
    50_000,
)

# Low-priority 11-bit probe; must not collide with simulator DBC traffic.
PROBE_FRAME_ID = 0x7FF
PROBE_PAYLOAD = bytes([0x55, 0xAA, 0xD7, 0x00, 0x00, 0x00, 0x00, 0x00])
PROBE_SEND_COUNT = 2
PROBE_SETTLE_S = 0.12
PROBE_LISTEN_S = 0.35
PROBE_RESET_COOLDOWN_S = 0.15

PROBE_DETECT_HINT = (
    "Autodetect sends short test frames at each standard bitrate. "
    "A wrong speed usually floods the bus with error frames; the cleanest probe wins. "
    "Another node on the bus (e.g. your datalogger) should be connected at the same rate."
)

BITRATE_PRESETS_BPS: tuple[int, ...] = (
    125_000,
    250_000,
    500_000,
    1_000_000,
)

AUTO_DETECT_LABEL = "Auto-detect..."
CUSTOM_LABEL = "Custom..."


@dataclass(frozen=True)
class BitrateDetectResult:
    bitrate: int | None
    message: str


@dataclass(frozen=True)
class _ProbeOutcome:
    bitrate: int
    opened: bool
    sends_ok: int
    fault_score: int
    issue: str = ""


def preset_label(bitrate_bps: int) -> str:
    if bitrate_bps >= 1_000_000 and bitrate_bps % 1_000_000 == 0:
        return f"{bitrate_bps // 1_000_000} Mbit/s ({bitrate_bps})"
    if bitrate_bps >= 1_000 and bitrate_bps % 1_000 == 0:
        return f"{bitrate_bps // 1_000} kbit/s ({bitrate_bps})"
    return f"{bitrate_bps} bit/s"


def combobox_values(*, include_auto: bool = True, include_custom: bool = True) -> tuple[str, ...]:
    values = [preset_label(bps) for bps in BITRATE_PRESETS_BPS]
    if include_custom:
        values.append(CUSTOM_LABEL)
    if include_auto:
        values.append(AUTO_DETECT_LABEL)
    return tuple(values)


def label_for_bitrate(bitrate_bps: int) -> str | None:
    if bitrate_bps in BITRATE_PRESETS_BPS:
        return preset_label(bitrate_bps)
    return None


def parse_bitrate_label(label: str) -> int | None:
    """Parse a preset combobox label or bare integer string to bps."""
    stripped = label.strip()
    if stripped in (AUTO_DETECT_LABEL, CUSTOM_LABEL):
        return None
    if stripped.isdigit():
        return int(stripped)
    if "(" in stripped and stripped.endswith(")"):
        inner = stripped[stripped.rfind("(") + 1 : -1].strip()
        if inner.isdigit():
            return int(inner)
    return None


def _is_unsupported_bitrate_error(exc: BaseException) -> bool:
    """True when the adapter rejects this bitrate (e.g. Kvaser non-standard rates)."""
    message = str(exc).lower()
    return (
        "cansetbusparams" in message
        or "error in parameter" in message
        or "invalid parameter" in message
        or "not supported" in message
    )


def _reset_kvaser_bus(bus: object | None, *, cooldown_s: float = PROBE_RESET_COOLDOWN_S) -> None:
    """Take the channel off-bus and close handles so the next bitrate can be tried."""
    if bus is None:
        return
    flush_tx = getattr(bus, "flush_tx_buffer", None)
    if callable(flush_tx):
        try:
            flush_tx()
        except Exception:
            pass
    shutdown = getattr(bus, "shutdown", None)
    if callable(shutdown):
        try:
            shutdown()
        except Exception:
            pass
    if cooldown_s > 0:
        time.sleep(cooldown_s)


def _probe_at_bitrate(bus: object, can_module: object) -> tuple[int, int, str]:
    """
    Send probe frames and listen for bus faults.

    Returns (sends_ok, fault_score, last_issue).
    """
    monitor = CanBusMonitor("autodetect")
    message_cls = can_module.Message
    can_error = getattr(can_module, "CanError", Exception)

    sends_ok = 0
    for _ in range(PROBE_SEND_COUNT):
        probe = message_cls(
            arbitration_id=PROBE_FRAME_ID,
            data=PROBE_PAYLOAD,
            is_extended_id=False,
        )
        try:
            bus.send(probe, timeout=0.05)
            monitor.record_send_success()
            sends_ok += 1
        except can_error as exc:
            monitor.record_send_failure(exc)
        monitor.poll(bus)
        time.sleep(PROBE_SETTLE_S)

    deadline = time.monotonic() + PROBE_LISTEN_S
    while time.monotonic() < deadline:
        monitor.poll(bus)
        time.sleep(0.02)

    return sends_ok, monitor.fault_score(), monitor.last_error_text()


def detect_bitrate(
    channel: int,
    *,
    interface: str = "kvaser",
    listen_s: float | None = None,
    min_valid_frames: int | None = None,
    _can_module: object | None = None,
) -> BitrateDetectResult:
    """
    Guess bus bitrate by sending probe frames at each candidate speed.

    Wrong bitrates typically cause error frames or send failures when another
    node (e.g. a datalogger) is on the bus. The channel is reset between attempts.
    """
    del listen_s, min_valid_frames  # legacy passive-listen API; probes replaced it.

    if _can_module is not None:
        can = _can_module
    else:
        try:
            import can as can_module
        except ImportError:
            return BitrateDetectResult(None, "python-can is not installed")
        can = can_module

    outcomes: list[_ProbeOutcome] = []
    skipped: list[str] = []

    for bitrate in AUTODETECT_CANDIDATES_BPS:
        bus = None
        try:
            bus = can.Bus(interface=interface, channel=channel, bitrate=bitrate)
            sends_ok, fault_score, issue = _probe_at_bitrate(bus, can)
            outcomes.append(
                _ProbeOutcome(
                    bitrate=bitrate,
                    opened=True,
                    sends_ok=sends_ok,
                    fault_score=fault_score,
                    issue=issue,
                )
            )
        except Exception as exc:
            if _is_unsupported_bitrate_error(exc):
                skipped.append(format_bitrate_short(bitrate))
                continue
            return BitrateDetectResult(
                None,
                f"Autodetect failed on channel {channel} at {format_bitrate_short(bitrate)}: {exc}",
            )
        finally:
            _reset_kvaser_bus(bus)

    opened = [item for item in outcomes if item.opened]
    if not opened:
        return BitrateDetectResult(None, f"Could not open channel {channel} for autodetect.")

    clean = [item for item in opened if item.sends_ok > 0 and item.fault_score == 0]
    if len(clean) == 1:
        winner = clean[0]
    elif len(clean) > 1:
        winner = min(clean, key=lambda item: AUTODETECT_CANDIDATES_BPS.index(item.bitrate))
    else:
        viable = [item for item in opened if item.sends_ok > 0]
        if not viable:
            summary = ", ".join(
                f"{format_bitrate_short(item.bitrate)}: could not send"
                for item in opened
            )
            message = f"Autodetect could not transmit probe frames on channel {channel} ({summary})."
            if skipped:
                message += f" Skipped unsupported rates: {', '.join(skipped)}."
            return BitrateDetectResult(None, message)

        winner = min(viable, key=lambda item: (item.fault_score, AUTODETECT_CANDIDATES_BPS.index(item.bitrate)))
        if winner.fault_score > 0:
            summary = ", ".join(
                f"{format_bitrate_short(item.bitrate)}: score {item.fault_score}"
                for item in opened
            )
            message = (
                f"Autodetect could not find a clean bitrate on channel {channel} ({summary}). "
                f"{PROBE_DETECT_HINT}"
            )
            if skipped:
                message += f" Skipped unsupported rates: {', '.join(skipped)}."
            return BitrateDetectResult(None, message)

    label = preset_label(winner.bitrate)
    detail = "no bus errors after probe frames"
    if winner.issue and winner.fault_score > 0:
        detail = winner.issue
    return BitrateDetectResult(
        winner.bitrate,
        f"Detected {label} on channel {channel} ({detail})",
    )


def format_bitrate_short(bitrate_bps: int) -> str:
    if bitrate_bps >= 1_000_000 and bitrate_bps % 1_000_000 == 0:
        return f"{bitrate_bps // 1_000_000} Mbit/s"
    if bitrate_bps >= 1_000 and bitrate_bps % 1_000 == 0:
        return f"{bitrate_bps // 1_000} kbit/s"
    return f"{bitrate_bps} bit/s"
