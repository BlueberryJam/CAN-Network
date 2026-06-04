from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass

# High ID reserved for load-padding frames (not used by vehicle DBCs).
FILLER_FRAME_ID = 0x7FE
FILLER_PAYLOAD = bytes(8)
LOAD_REGULATION_HYSTERESIS_PERCENT = 1.5
MAX_FILLER_FRAMES_PER_TICK = 120
FILLER_PACE_GAIN = 2.0


def frame_bits_on_bus(*, dlc: int, is_fd: bool, is_extended_id: bool = False) -> int:
    """Approximate on-wire bit count including stuffing and inter-frame space."""
    dlc = max(0, min(64, dlc))
    if is_fd:
        # Arbitration + control + data field estimate (nominal + data phase averaged).
        return 25 + 55 + 8 * dlc
    if is_extended_id:
        return 80 + 8 * dlc
    return 55 + 8 * dlc


@dataclass(frozen=True)
class _BitSample:
    timestamp: float
    bits: int


class BusLoadTracker:
    """Rolling-window bus load per network name."""

    def __init__(self, *, window_s: float = 1.0) -> None:
        self._window_s = window_s
        self._samples: dict[str, deque[_BitSample]] = {}

    def record(self, network: str, bits: int, *, timestamp: float | None = None) -> None:
        if bits <= 0:
            return
        when = time.monotonic() if timestamp is None else timestamp
        samples = self._samples.get(network)
        if samples is None:
            samples = deque()
            self._samples[network] = samples
        samples.append(_BitSample(when, bits))
        self._prune(network, when)

    def load_percent(self, network: str, bitrate: int, *, timestamp: float | None = None) -> float:
        if bitrate <= 0:
            return 0.0
        now = time.monotonic() if timestamp is None else timestamp
        bits, window = self._bits_and_window(network, now)
        if bits <= 0:
            return 0.0
        return min(100.0, (bits / (bitrate * window)) * 100.0)

    def bits_deficit_for_target(
        self,
        network: str,
        bitrate: int,
        target_percent: float,
        *,
        timestamp: float | None = None,
    ) -> int:
        """Bits still needed in the rolling window to reach target_percent."""
        if bitrate <= 0 or target_percent <= 0:
            return 0
        now = time.monotonic() if timestamp is None else timestamp
        current_bits, window = self._bits_and_window(network, now)
        target_bits = (target_percent / 100.0) * bitrate * window
        return max(0, int(target_bits - current_bits))

    def should_skip_scheduled(
        self,
        network: str,
        bitrate: int,
        target_percent: float,
        *,
        timestamp: float | None = None,
    ) -> bool:
        if target_percent <= 0:
            return False
        now = time.monotonic() if timestamp is None else timestamp
        current = self.load_percent(network, bitrate, timestamp=now)
        return current > target_percent + LOAD_REGULATION_HYSTERESIS_PERCENT

    def filler_frames_for_target(
        self,
        network: str,
        bitrate: int,
        target_percent: float,
        *,
        is_fd: bool,
        tick_s: float = 0.001,
        timestamp: float | None = None,
    ) -> int:
        if target_percent <= 0 or bitrate <= 0:
            return 0
        now = time.monotonic() if timestamp is None else timestamp
        current = self.load_percent(network, bitrate, timestamp=now)
        gap_percent = target_percent - current
        if gap_percent <= LOAD_REGULATION_HYSTERESIS_PERCENT:
            return 0
        bits_per_frame = frame_bits_on_bus(dlc=len(FILLER_PAYLOAD), is_fd=is_fd)
        tick_budget = int(bitrate * tick_s * (gap_percent / 100.0) * FILLER_PACE_GAIN)
        deficit = self.bits_deficit_for_target(network, bitrate, target_percent, timestamp=now)
        send_bits = min(deficit, max(tick_budget, bits_per_frame))
        return min(MAX_FILLER_FRAMES_PER_TICK, send_bits // bits_per_frame)

    def _bits_and_window(self, network: str, now: float) -> tuple[int, float]:
        self._prune(network, now)
        samples = self._samples.get(network)
        if not samples:
            return 0, self._window_s
        total_bits = sum(sample.bits for sample in samples)
        window = min(self._window_s, max(now - samples[0].timestamp, 0.001))
        return total_bits, window

    def _prune(self, network: str, now: float) -> None:
        samples = self._samples.get(network)
        if not samples:
            return
        cutoff = now - self._window_s
        while samples and samples[0].timestamp < cutoff:
            samples.popleft()


class LoadTargetRegistry:
    """Thread-safe target bus load (%) per network. 0 = natural DBC traffic only."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._targets: dict[str, float] = {}

    def set(self, network: str, percent: float) -> None:
        with self._lock:
            self._targets[network] = max(0.0, min(100.0, float(percent)))

    def get(self, network: str) -> float:
        with self._lock:
            return self._targets.get(network, 0.0)
