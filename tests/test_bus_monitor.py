from __future__ import annotations

import unittest
from unittest.mock import Mock

from can_vehicle_sim.bus_monitor import CanBusMonitor, classify_send_exception, describe_error_frame


class BusMonitorTests(unittest.TestCase):
    def test_classify_tx_buffer_overflow(self) -> None:
        exc = Exception("Function canWrite failed - Transmit buffer overflow [Error Code -13]")
        self.assertEqual(classify_send_exception(exc), "tx_buffer_overflow")

    def test_tx_buffer_overflow_becomes_fault(self) -> None:
        monitor = CanBusMonitor("CAN2")
        exc = Exception("Transmit buffer overflow [Error Code -13]")
        for _ in range(3):
            monitor.record_send_failure(exc)
        self.assertIn("FAULT", monitor.health_label())
        self.assertIn("not acknowledging", monitor.last_error_text())

    def test_error_frame_from_recv(self) -> None:
        monitor = CanBusMonitor("CAN1")
        error_message = Mock()
        error_message.is_error_frame = True
        error_message.arbitration_id = 0x0800
        error_message.data = b""

        bus = Mock(spec=["recv"])
        bus.recv = Mock(side_effect=[error_message, None])

        monitor.poll(bus)
        self.assertIn("CAN error frame", monitor.last_error_text())
        self.assertIn("stuff error", describe_error_frame(0x0800))

    def test_stats_error_frame_delta(self) -> None:
        monitor = CanBusMonitor("CAN1")
        stats = Mock(err_frame=0, overruns=0)
        bus = Mock()
        bus.recv = Mock(return_value=None)
        bus.get_stats = Mock(return_value=stats)

        monitor.poll(bus)
        stats.err_frame = 4
        monitor.poll(bus)
        self.assertIn("error frame", monitor.last_error_text().lower())


if __name__ == "__main__":
    unittest.main()
