from __future__ import annotations

import time
from dataclasses import dataclass

try:
    from can.interfaces.kvaser import constants as kvaser_constants
except ImportError:  # pragma: no cover - optional at import time
    kvaser_constants = None


def describe_error_frame(arbitration_id: int, data: bytes | None = None) -> str:
    """Human-readable summary of a classical CAN error frame."""
    if kvaser_constants is None:
        return f"CAN error frame (id=0x{arbitration_id:X})"

    labels: list[str] = []
    error_id = arbitration_id & kvaser_constants.canMSGERR_MASK
    mapping = (
        (kvaser_constants.canMSGERR_HW_OVERRUN, "hardware overrun"),
        (kvaser_constants.canMSGERR_SW_OVERRUN, "software overrun"),
        (kvaser_constants.canMSGERR_STUFF, "stuff error"),
        (kvaser_constants.canMSGERR_FORM, "form error"),
        (kvaser_constants.canMSGERR_CRC, "CRC error"),
        (kvaser_constants.canMSGERR_BIT0, "bit error (dominant)"),
        (kvaser_constants.canMSGERR_BIT1, "bit error (recessive)"),
    )
    for flag, label in mapping:
        if error_id & flag:
            labels.append(label)
    if error_id & kvaser_constants.canMSGERR_BUSERR:
        labels.append("bus error")
    if not labels:
        labels.append(f"error code 0x{error_id:X}")
    detail = ", ".join(labels)
    if data:
        detail = f"{detail} (data={data.hex()})"
    return detail


def classify_send_exception(exc: Exception) -> str:
    text = str(exc).lower()
    if "transmit buffer" in text or "tx buffer" in text or "txbufofl" in text:
        return "tx_buffer_overflow"
    if "bus off" in text or "busoff" in text or "bus-off" in text:
        return "bus_off"
    if "hardware" in text:
        return "hardware"
    if "timeout" in text:
        return "timeout"
    if "ack" in text:
        return "ack"
    return "other"


@dataclass
class BusMonitorState:
    last_issue: str = ""
    error_frame_events: int = 0
    send_failure_events: int = 0
    tx_buffer_overflow_events: int = 0
    consecutive_tx_buffer_overflows: int = 0
    hardware_overruns: int = 0
    last_error_frame_at: float | None = None
    last_send_failure_at: float | None = None
    _stats_err_frames: int | None = None
    _stats_overruns: int | None = None


class CanBusMonitor:
    """Tracks CAN faults by polling RX error frames and Kvaser bus statistics."""

    TX_BUFFER_FAULT_THRESHOLD = 3
    MAX_RECV_DRAIN_PER_POLL = 64

    def __init__(self, network_name: str) -> None:
        self.network_name = network_name
        self._state = BusMonitorState()

    def poll(self, bus: object) -> None:
        recv = getattr(bus, "recv", None)
        if callable(recv):
            drained = 0
            while drained < self.MAX_RECV_DRAIN_PER_POLL:
                drained += 1
                try:
                    message = recv(timeout=0.0)
                except Exception as exc:
                    self._set_issue(f"Receive failed: {exc}")
                    break
                if message is None:
                    break
                if getattr(message, "is_error_frame", False):
                    self._record_error_frame(
                        int(getattr(message, "arbitration_id", 0)),
                        bytes(getattr(message, "data", b"") or b""),
                    )
        self._poll_stats(bus)

    def record_send_failure(self, exc: Exception) -> None:
        now = time.monotonic()
        kind = classify_send_exception(exc)
        self._state.send_failure_events += 1
        self._state.last_send_failure_at = now

        if kind == "tx_buffer_overflow":
            self._state.tx_buffer_overflow_events += 1
            self._state.consecutive_tx_buffer_overflows += 1
            recent = (
                self._state.last_send_failure_at is not None
                and self._state.consecutive_tx_buffer_overflows >= self.TX_BUFFER_FAULT_THRESHOLD
            )
            if recent:
                self._set_issue(
                    "Transmit buffer overflow — bus may be off, disconnected, wrong bitrate, "
                    "or not acknowledging frames"
                )
            else:
                self._set_issue(str(exc))
            return

        self._state.consecutive_tx_buffer_overflows = 0
        if kind == "bus_off":
            self._set_issue(f"Controller bus off: {exc}")
        elif kind == "hardware":
            self._set_issue(f"CAN hardware error: {exc}")
        else:
            self._set_issue(str(exc))

    def record_send_success(self) -> None:
        self._state.consecutive_tx_buffer_overflows = 0

    def health_label(self) -> str:
        if self._state.last_issue:
            if self._is_bus_fault():
                return f"FAULT: {self._state.last_issue}"
            return f"WARN: {self._state.last_issue}"
        if self._state.error_frame_events:
            return f"OK (recovered, {self._state.error_frame_events} error frame(s) seen)"
        return "OK"

    def last_error_text(self) -> str:
        return self._state.last_issue

    @property
    def error_frame_events(self) -> int:
        return self._state.error_frame_events

    @property
    def send_failure_events(self) -> int:
        return self._state.send_failure_events

    def fault_score(self) -> int:
        """Higher means worse; used to rank autodetect probe attempts."""
        score = self._state.error_frame_events * 10 + self._state.send_failure_events * 5
        if self._is_bus_fault():
            score += 100
        return score

    def _is_bus_fault(self) -> bool:
        issue = self._state.last_issue.lower()
        if "bus off" in issue or "bus fault" in issue:
            return True
        if self._state.consecutive_tx_buffer_overflows >= self.TX_BUFFER_FAULT_THRESHOLD:
            return True
        if self._state.error_frame_events >= 5:
            return True
        if self._state.last_error_frame_at is not None:
            if time.monotonic() - self._state.last_error_frame_at < 2.0:
                return True
        return False

    def _record_error_frame(self, arbitration_id: int, data: bytes) -> None:
        now = time.monotonic()
        self._state.error_frame_events += 1
        self._state.last_error_frame_at = now
        detail = describe_error_frame(arbitration_id, data)
        self._set_issue(f"CAN error frame: {detail}")

    def _poll_stats(self, bus: object) -> None:
        get_stats = getattr(bus, "get_stats", None)
        if not callable(get_stats):
            return
        try:
            stats = get_stats()
        except Exception as exc:
            self._set_issue(f"Could not read bus statistics: {exc}")
            return

        err_frames = int(getattr(stats, "err_frame", 0))
        overruns = int(getattr(stats, "overruns", 0))

        if self._state._stats_err_frames is None:
            self._state._stats_err_frames = err_frames
            self._state._stats_overruns = overruns
            return

        previous_err = self._state._stats_err_frames
        previous_over = self._state._stats_overruns or 0
        self._state._stats_err_frames = err_frames
        self._state._stats_overruns = overruns

        new_errors = err_frames - previous_err
        new_overruns = overruns - previous_over
        if new_errors > 0:
            self._state.error_frame_events += new_errors
            self._state.last_error_frame_at = time.monotonic()
            self._set_issue(
                f"Bus statistics report {new_errors} new error frame(s) "
                f"({err_frames} total on channel)"
            )
        if new_overruns > 0:
            self._state.hardware_overruns += new_overruns
            self._set_issue(f"Receive overrun ({new_overruns} new, {overruns} total)")

    def _set_issue(self, message: str) -> None:
        self._state.last_issue = message
