from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass, replace
from typing import Callable

from .bus_load import (
    FILLER_FRAME_ID,
    FILLER_PAYLOAD,
    BusLoadTracker,
    LOAD_REGULATION_HYSTERESIS_PERCENT,
    LoadTargetRegistry,
    frame_bits_on_bus,
)
from .bus_monitor import CanBusMonitor

from .config import AppConfig, CanNetworkConfig
from .dbc_loader import LoadedMessage, load_messages
from .model import VehicleModel


StatusCallback = Callable[["SimulatorStatus"], None]


def _agent_debug_log(location: str, message: str, data: dict[str, object], hypothesis_id: str) -> None:
    try:
        with open(r"c:\Users\Influ\Documents\CAN Network\debug-beada0.log", "a", encoding="utf-8") as handle:
            handle.write(
                json.dumps(
                    {
                        "sessionId": "beada0",
                        "runId": "initial",
                        "hypothesisId": hypothesis_id,
                        "location": location,
                        "message": message,
                        "data": data,
                        "timestamp": int(time.time() * 1000),
                    },
                    separators=(",", ":"),
                )
                + "\n"
            )
    except OSError:
        pass


@dataclass(frozen=True)
class SimulatorStatus:
    running: bool
    dry_run: bool
    scenario: str
    elapsed_s: float
    messages_sent: int
    can1_messages_sent: int
    can2_messages_sent: int
    can1_health: str
    can2_health: str
    can1_bus_load_percent: float = 0.0
    can2_bus_load_percent: float = 0.0
    vehicle_speed: float = 0.0
    engine_speed: float = 0.0
    last_error: str = ""


class DryRunBus:
    def poll(self) -> None:
        return

    def send(self, frame_id: int, data: bytes, *, is_fd: bool, bitrate_switch: bool) -> bool:
        # #region agent log
        _agent_debug_log(
            "src/can_vehicle_sim/simulator.py:57",
            "dry-run send path used",
            {
                "frame_id": hex(frame_id),
                "dlc": len(data),
                "is_fd": is_fd,
                "bitrate_switch": is_fd and bitrate_switch,
            },
            "G",
        )
        # #endregion
        return True

    def health(self) -> str:
        return "dry-run"

    def shutdown(self) -> None:
        return


class PythonCanBus:
    def __init__(self, interface: str, network: CanNetworkConfig) -> None:
        try:
            import can
        except ImportError as exc:  # pragma: no cover - depends on installed deps
            raise RuntimeError(
                "python-can is required for Kvaser output. Install dependencies with: "
                "python -m pip install -r requirements.txt"
            ) from exc

        self._can = can
        self._network = network
        self._monitor = CanBusMonitor(network.name)
        bus_kwargs = {
            "interface": interface,
            "channel": network.channel,
            "bitrate": network.bitrate,
        }
        if network.fd:
            bus_kwargs["fd"] = True
            if network.data_bitrate is not None:
                bus_kwargs["data_bitrate"] = network.data_bitrate
        # #region agent log
        _agent_debug_log(
            "src/can_vehicle_sim/simulator.py:65",
            "opening python-can bus",
            {
                "interface": interface,
                "network": network.name,
                "channel": network.channel,
                "bitrate": network.bitrate,
                "fd": network.fd,
                "data_bitrate": network.data_bitrate,
                "bitrate_switch": network.bitrate_switch,
                "bus_kwargs": bus_kwargs,
            },
            "A,B",
        )
        # #endregion
        try:
            self._bus = can.Bus(**bus_kwargs)
        except Exception as exc:
            _msg = str(exc).lower()
            if any(k in _msg for k in ("removed", "not inserted", "-26", "not found")):
                raise RuntimeError(
                    f"Kvaser {network.name} channel {network.channel} not found — "
                    "check the USB connection then click Refresh."
                ) from exc
            raise
        # #region agent log
        _agent_debug_log(
            "src/can_vehicle_sim/simulator.py:84",
            "opened python-can bus",
            {
                "network": network.name,
                "channel": network.channel,
                "bus_class": type(self._bus).__name__,
                "state": getattr(getattr(self._bus, "state", None), "name", str(getattr(self._bus, "state", ""))),
                "has_flush_tx_buffer": callable(getattr(self._bus, "flush_tx_buffer", None)),
            },
            "A,B,E",
        )
        # #endregion

    def send(self, frame_id: int, data: bytes, *, is_fd: bool, bitrate_switch: bool) -> bool:
        message = self._can.Message(
            arbitration_id=frame_id,
            data=data,
            is_extended_id=False,
            is_fd=is_fd,
            bitrate_switch=is_fd and bitrate_switch,
        )
        try:
            self._bus.send(message)
            self._monitor.record_send_success()
            return True
        except self._can.CanError as exc:
            self._monitor.record_send_failure(exc)
            # #region agent log
            _agent_debug_log(
                "src/can_vehicle_sim/simulator.py:103",
                "python-can send failed",
                {
                    "network": self._network.name,
                    "channel": self._network.channel,
                    "bitrate": self._network.bitrate,
                    "fd": self._network.fd,
                    "data_bitrate": self._network.data_bitrate,
                    "configured_bitrate_switch": self._network.bitrate_switch,
                    "frame_id": hex(frame_id),
                    "dlc": len(data),
                    "is_fd": is_fd,
                    "bitrate_switch": is_fd and bitrate_switch,
                    "exception_class": type(exc).__name__,
                    "exception": str(exc),
                    "exception_args": [str(arg) for arg in exc.args],
                    "bus_state": getattr(getattr(self._bus, "state", None), "name", str(getattr(self._bus, "state", ""))),
                    "is_transmit_buffer_full": self._is_transmit_buffer_full(exc),
                },
                "C,D,E",
            )
            # #endregion
            if not self._is_transmit_buffer_full(exc):
                raise
            self._flush_tx_buffer()
            # #region agent log
            _agent_debug_log(
                "src/can_vehicle_sim/simulator.py:130",
                "transmit buffer full was flushed",
                {
                    "network": self._network.name,
                    "channel": self._network.channel,
                    "frame_id": hex(frame_id),
                    "bus_state": getattr(getattr(self._bus, "state", None), "name", str(getattr(self._bus, "state", ""))),
                },
                "D",
            )
            # #endregion
            return False

    def poll(self) -> None:
        self._monitor.poll(self._bus)

    def health(self) -> str:
        return self._monitor.health_label()

    def last_error_text(self) -> str:
        return self._monitor.last_error_text()

    @staticmethod
    def _is_transmit_buffer_full(exc: Exception) -> bool:
        text = str(exc).lower()
        return "transmit buffer" in text or "tx buffer" in text or "txbufofl" in text

    def _flush_tx_buffer(self) -> None:
        flush = getattr(self._bus, "flush_tx_buffer", None)
        if flush:
            flush()

    def shutdown(self) -> None:
        self._bus.shutdown()


class VehicleCanSimulator:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.messages = load_messages(config.dbc_directory, config.dbc_files)
        self._alive_counters: dict[str, int] = {}
        configured_networks = {network.name for network in config.can.networks}
        missing_networks = {message.network for message in self.messages} - configured_networks
        if missing_networks:
            missing = ", ".join(sorted(missing_networks))
            raise ValueError(f"DBC files reference unconfigured CAN network(s): {missing}")

    def run(
        self,
        *,
        scenario: str | None = None,
        dry_run: bool | None = None,
        channel: int | None = None,
        bitrate: int | None = None,
        network_channels: dict[str, int] | None = None,
        network_bitrates: dict[str, int] | None = None,
        network_data_bitrates: dict[str, int] | None = None,
        dry_run_networks: set[str] | None = None,
        duration_s: float | None = None,
        stop_event: threading.Event | None = None,
        status_callback: StatusCallback | None = None,
        status_interval_s: float | None = None,
        load_targets: LoadTargetRegistry | None = None,
    ) -> SimulatorStatus:
        selected_scenario = scenario or self.config.simulation.scenario
        selected_dry_run = self.config.simulation.dry_run if dry_run is None else dry_run
        selected_networks = self._select_networks(
            channel=channel,
            bitrate=bitrate,
            network_channels=network_channels,
            network_bitrates=network_bitrates,
            network_data_bitrates=network_data_bitrates,
        )
        # #region agent log
        _agent_debug_log(
            "src/can_vehicle_sim/simulator.py:162",
            "simulator run entered",
            {
                "scenario": selected_scenario,
                "dry_run": selected_dry_run,
                "selected_networks": {
                    name: {
                        "channel": network.channel,
                        "bitrate": network.bitrate,
                        "fd": network.fd,
                        "data_bitrate": network.data_bitrate,
                        "bitrate_switch": network.bitrate_switch,
                        "dry_run": selected_dry_run or name in (dry_run_networks or set()),
                    }
                    for name, network in selected_networks.items()
                },
            },
            "F,G,H",
        )
        # #endregion
        stop_event = stop_event or threading.Event()
        status_interval = (
            self.config.simulation.status_interval_s
            if status_interval_s is None
            else status_interval_s
        )

        buses = self._open_buses(selected_networks, dry_run=selected_dry_run, dry_run_networks=dry_run_networks)

        model = VehicleModel(scenario=selected_scenario, seed=self.config.simulation.seed)
        next_due = self._initial_schedule()
        messages_sent = 0
        messages_sent_by_network = {network.name: 0 for network in self.config.can.networks}
        bus_load = BusLoadTracker()
        dbc_bus_load = BusLoadTracker()
        targets = load_targets or LoadTargetRegistry()
        active_network_names = {message.network for message in self.messages}
        filler_accumulator: dict[str, float] = {}
        start = time.monotonic()
        last_tick_time = start
        last_status = 0.0
        last_error = ""

        try:
            while not stop_event.is_set():
                self._poll_buses(buses)
                now = time.monotonic()
                actual_tick_s = max(0.001, min(0.1, now - last_tick_time))
                last_tick_time = now
                elapsed = now - start
                if duration_s is not None and elapsed >= duration_s:
                    break

                model.update(elapsed)
                dbc_frames_sent: dict[str, int] = {}
                for loaded in self.messages:
                    if elapsed + 0.0005 >= next_due[loaded.name]:
                        network = selected_networks[loaded.network]
                        next_due[loaded.name] += loaded.cycle_time_ms / 1000.0
                        if next_due[loaded.name] < elapsed:
                            next_due[loaded.name] = elapsed + loaded.cycle_time_ms / 1000.0
                        target_load = targets.get(loaded.network)
                        if target_load > 0 and bus_load.should_skip_scheduled(
                            loaded.network,
                            network.bitrate,
                            target_load,
                            timestamp=now,
                        ):
                            continue
                        data = self._encode_message(loaded, model)
                        if not buses[loaded.network].send(
                            loaded.frame_id,
                            data,
                            is_fd=network.fd,
                            bitrate_switch=network.bitrate_switch,
                        ):
                            continue
                        _dbc_bits = frame_bits_on_bus(dlc=len(data), is_fd=network.fd)
                        bus_load.record(loaded.network, _dbc_bits, timestamp=now)
                        dbc_bus_load.record(loaded.network, _dbc_bits, timestamp=now)
                        messages_sent += 1
                        messages_sent_by_network[loaded.network] = messages_sent_by_network.get(loaded.network, 0) + 1
                        dbc_frames_sent[loaded.network] = dbc_frames_sent.get(loaded.network, 0) + 1

                for network_name in active_network_names:
                    if network_name not in buses:
                        continue
                    network = selected_networks[network_name]
                    target_load = targets.get(network_name)
                    if target_load <= 0:
                        continue

                    _filler_bits = frame_bits_on_bus(dlc=8, is_fd=network.fd)

                    # Overshoot guard: back off if combined load already exceeds target.
                    combined_pct = bus_load.load_percent(network_name, network.bitrate, timestamp=now)
                    if combined_pct >= target_load + LOAD_REGULATION_HYSTERESIS_PERCENT:
                        filler_accumulator[network_name] = 0.0
                        continue

                    # Compute the exact per-tick filler rate from DBC-only load and
                    # carry the fractional remainder forward so the long-run average
                    # precisely hits the target (no truncation drift).
                    dbc_pct = dbc_bus_load.load_percent(network_name, network.bitrate, timestamp=now)
                    filler_pct_needed = max(0.0, target_load - dbc_pct)
                    filler_bps = filler_pct_needed / 100.0 * network.bitrate
                    filler_exact = filler_bps * actual_tick_s / _filler_bits + filler_accumulator.get(network_name, 0.0)
                    filler_count = int(filler_exact)
                    filler_accumulator[network_name] = filler_exact - filler_count

                    # Never exceed remaining wire capacity this tick.
                    _wire_budget = max(
                        0,
                        int(network.bitrate * actual_tick_s / _filler_bits)
                        - dbc_frames_sent.get(network_name, 0),
                    )
                    filler_count = min(filler_count, _wire_budget)
                    if filler_count <= 0:
                        continue

                    for _ in range(filler_count):
                        sent_at = time.monotonic()
                        if not buses[network_name].send(
                            FILLER_FRAME_ID,
                            os.urandom(8),
                            is_fd=network.fd,
                            bitrate_switch=network.bitrate_switch,
                        ):
                            break
                        bus_load.record(network_name, _filler_bits, timestamp=sent_at)
                        messages_sent += 1
                        messages_sent_by_network[network_name] = messages_sent_by_network.get(network_name, 0) + 1

                if status_callback and elapsed - last_status >= status_interval:
                    last_status = elapsed
                    last_error = self._collect_bus_errors(buses)
                    self._emit_status(
                        status_callback,
                        running=True,
                        dry_run=selected_dry_run,
                        scenario=selected_scenario,
                        elapsed_s=elapsed,
                        messages_sent=messages_sent,
                        messages_sent_by_network=messages_sent_by_network,
                        bus_health_by_network=self._bus_health(buses),
                        bus_load=bus_load,
                        network_bitrates={name: net.bitrate for name, net in selected_networks.items()},
                        model=model,
                        last_error=last_error,
                    )

                time.sleep(0.001)
        except Exception as exc:
            last_error = self._collect_bus_errors(buses) or str(exc)
            # #region agent log
            _agent_debug_log(
                "src/can_vehicle_sim/simulator.py:246",
                "simulator run failed",
                {
                    "exception_class": type(exc).__name__,
                    "exception": str(exc),
                    "messages_sent": messages_sent,
                    "messages_sent_by_network": messages_sent_by_network,
                    "bus_health_by_network": self._bus_health(buses),
                },
                "C,D,E",
            )
            # #endregion
            self._emit_status(
                status_callback,
                running=False,
                dry_run=selected_dry_run,
                scenario=selected_scenario,
                elapsed_s=time.monotonic() - start,
                messages_sent=messages_sent,
                messages_sent_by_network=messages_sent_by_network,
                bus_health_by_network=self._bus_health(buses),
                bus_load=bus_load,
                network_bitrates={name: net.bitrate for name, net in selected_networks.items()},
                model=model,
                last_error=last_error,
            )
            raise
        finally:
            for bus in buses.values():
                bus.shutdown()

        elapsed = time.monotonic() - start
        final_status = self._build_status(
            running=False,
            dry_run=selected_dry_run,
            scenario=selected_scenario,
            elapsed_s=elapsed,
            messages_sent=messages_sent,
            messages_sent_by_network=messages_sent_by_network,
            bus_health_by_network=self._bus_health(buses),
            bus_load=bus_load,
            network_bitrates={name: net.bitrate for name, net in selected_networks.items()},
            model=model,
            last_error=self._collect_bus_errors(buses) or last_error,
        )
        if status_callback:
            status_callback(final_status)
        return final_status

    def _encode_message(self, loaded: LoadedMessage, model: VehicleModel) -> bytes:
        payload: dict[str, int | float] = {}
        for signal in loaded.message.signals:
            if signal.name.endswith("AliveCounter"):
                payload[signal.name] = self._next_alive_counter(signal.name)
            else:
                payload[signal.name] = model.signal_value(signal)
        return loaded.message.encode(payload, strict=True)

    def _initial_schedule(self) -> dict[str, float]:
        if not self.messages:
            return {}
        spacing_s = min(message.cycle_time_ms for message in self.messages) / 1000.0
        spacing_s /= len(self.messages)
        return {message.name: index * spacing_s for index, message in enumerate(self.messages)}

    def _select_networks(
        self,
        *,
        channel: int | None,
        bitrate: int | None,
        network_channels: dict[str, int] | None,
        network_bitrates: dict[str, int] | None,
        network_data_bitrates: dict[str, int] | None,
    ) -> dict[str, CanNetworkConfig]:
        networks = {network.name: network for network in self.config.can.networks}
        legacy_network = "CAN1" if "CAN1" in networks else next(iter(networks))
        if channel is not None:
            networks[legacy_network] = replace(networks[legacy_network], channel=channel)
        if bitrate is not None:
            networks[legacy_network] = replace(networks[legacy_network], bitrate=bitrate)

        for name, value in (network_channels or {}).items():
            networks[name] = replace(networks[name], channel=value)
        for name, value in (network_bitrates or {}).items():
            networks[name] = replace(networks[name], bitrate=value)
        for name, value in (network_data_bitrates or {}).items():
            networks[name] = replace(networks[name], data_bitrate=value)
        return networks

    def _open_buses(
        self,
        networks: dict[str, CanNetworkConfig],
        *,
        dry_run: bool,
        dry_run_networks: set[str] | None = None,
    ) -> dict[str, DryRunBus | PythonCanBus]:
        active_networks = {message.network for message in self.messages}
        dry_networks = dry_run_networks or set()
        return {
            name: DryRunBus() if dry_run or name in dry_networks else PythonCanBus(self.config.can.interface, network)
            for name, network in networks.items()
            if name in active_networks
        }

    def _poll_buses(self, buses: dict[str, DryRunBus | PythonCanBus]) -> None:
        for bus in buses.values():
            bus.poll()

    @staticmethod
    def _collect_bus_errors(buses: dict[str, DryRunBus | PythonCanBus]) -> str:
        issues: list[str] = []
        for name, bus in buses.items():
            if isinstance(bus, PythonCanBus):
                text = bus.last_error_text()
                if text:
                    issues.append(f"{name}: {text}")
        return "; ".join(issues)

    def _bus_health(self, buses: dict[str, DryRunBus | PythonCanBus]) -> dict[str, str]:
        return {name: bus.health() for name, bus in buses.items()}

    def _next_alive_counter(self, name: str) -> int:
        value = self._alive_counters.get(name, -1) + 1
        value %= 16
        self._alive_counters[name] = value
        return value

    def _build_status(
        self,
        *,
        running: bool,
        dry_run: bool,
        scenario: str,
        elapsed_s: float,
        messages_sent: int,
        messages_sent_by_network: dict[str, int],
        bus_health_by_network: dict[str, str],
        bus_load: BusLoadTracker,
        network_bitrates: dict[str, int],
        model: VehicleModel,
        last_error: str,
    ) -> SimulatorStatus:
        return SimulatorStatus(
            running=running,
            dry_run=dry_run,
            scenario=scenario,
            elapsed_s=elapsed_s,
            messages_sent=messages_sent,
            can1_messages_sent=messages_sent_by_network.get("CAN1", 0),
            can2_messages_sent=messages_sent_by_network.get("CAN2", 0),
            can1_health=bus_health_by_network.get("CAN1", ""),
            can2_health=bus_health_by_network.get("CAN2", ""),
            can1_bus_load_percent=bus_load.load_percent("CAN1", network_bitrates.get("CAN1", 0)),
            can2_bus_load_percent=bus_load.load_percent("CAN2", network_bitrates.get("CAN2", 0)),
            vehicle_speed=float(model.values.get("VehicleSpeed", 0.0)),
            engine_speed=float(model.values.get("EngineSpeed", 0.0)),
            last_error=last_error,
        )

    def _emit_status(
        self,
        status_callback: StatusCallback | None,
        *,
        running: bool,
        dry_run: bool,
        scenario: str,
        elapsed_s: float,
        messages_sent: int,
        messages_sent_by_network: dict[str, int],
        bus_health_by_network: dict[str, str],
        bus_load: BusLoadTracker,
        network_bitrates: dict[str, int],
        model: VehicleModel,
        last_error: str,
    ) -> None:
        if not status_callback:
            return
        status_callback(
            self._build_status(
                running=running,
                dry_run=dry_run,
                scenario=scenario,
                elapsed_s=elapsed_s,
                messages_sent=messages_sent,
                messages_sent_by_network=messages_sent_by_network,
                bus_health_by_network=bus_health_by_network,
                bus_load=bus_load,
                network_bitrates=network_bitrates,
                model=model,
                last_error=last_error,
            )
        )
