import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from can_vehicle_sim.can_bitrate import (
    AUTO_DETECT_LABEL,
    AUTODETECT_CANDIDATES_BPS,
    CUSTOM_LABEL,
    PROBE_FRAME_ID,
    combobox_values,
    detect_bitrate,
    label_for_bitrate,
    parse_bitrate_label,
    preset_label,
)


class _FakeErrorFrame:
    is_error_frame = True
    is_remote_frame = False
    arbitration_id = 0
    data = b""


class CanBitrateTests(unittest.TestCase):
    def test_preset_label(self) -> None:
        self.assertEqual(preset_label(500_000), "500 kbit/s (500000)")
        self.assertEqual(preset_label(1_000_000), "1 Mbit/s (1000000)")

    def test_parse_bitrate_label(self) -> None:
        self.assertEqual(parse_bitrate_label("500 kbit/s (500000)"), 500_000)
        self.assertEqual(parse_bitrate_label("500000"), 500_000)
        self.assertIsNone(parse_bitrate_label(AUTO_DETECT_LABEL))
        self.assertIsNone(parse_bitrate_label(CUSTOM_LABEL))

    def test_label_for_bitrate(self) -> None:
        self.assertEqual(label_for_bitrate(250_000), "250 kbit/s (250000)")
        self.assertIsNone(label_for_bitrate(333_333))

    def test_combobox_values_include_auto_and_custom(self) -> None:
        values = combobox_values()
        self.assertIn(AUTO_DETECT_LABEL, values)
        self.assertIn(CUSTOM_LABEL, values)

    def _build_mock_can(self, fault_at: set[int]) -> MagicMock:
        mock_can = MagicMock()
        mock_can.CanError = type("CanError", (Exception,), {})
        mock_can.Message = MagicMock(side_effect=lambda **kwargs: SimpleNamespace(**kwargs))

        def open_bus(**kwargs: object) -> MagicMock:
            bitrate = int(kwargs["bitrate"])  # type: ignore[arg-type]
            bus = MagicMock()

            def recv(timeout: float = 0.0) -> object | None:
                del timeout
                if bitrate in fault_at:
                    return _FakeErrorFrame()
                return None

            bus.recv.side_effect = recv
            return bus

        mock_can.Bus.side_effect = open_bus
        return mock_can

    def _run_detect(self, mock_can: MagicMock) -> object:
        with patch("can_vehicle_sim.can_bitrate.PROBE_RESET_COOLDOWN_S", 0.0):
            with patch("can_vehicle_sim.can_bitrate.PROBE_SETTLE_S", 0.0):
                with patch("can_vehicle_sim.can_bitrate.PROBE_LISTEN_S", 0.01):
                    return detect_bitrate(0, _can_module=mock_can)

    def test_detect_picks_clean_bitrate(self) -> None:
        mock_can = self._build_mock_can({500_000, 125_000, 1_000_000, 100_000, 50_000})
        result = self._run_detect(mock_can)
        self.assertEqual(result.bitrate, 250_000)
        self.assertIn("250 kbit/s", result.message)

    def test_detect_skips_unsupported_bitrates(self) -> None:
        mock_can = MagicMock()
        mock_can.CanError = type("CanError", (Exception,), {})
        mock_can.Message = MagicMock()

        def open_bus(**kwargs: object) -> MagicMock:
            if kwargs.get("bitrate") == 1_000_000:
                raise RuntimeError(
                    "Function canSetBusParams failed - Error in parameter [Error Code -1]"
                )
            bus = MagicMock()
            bus.recv.return_value = None
            return bus

        mock_can.Bus.side_effect = open_bus
        result = self._run_detect(mock_can)
        self.assertEqual(result.bitrate, 250_000)

    def test_detect_returns_message_when_all_faulty(self) -> None:
        mock_can = self._build_mock_can(set(AUTODETECT_CANDIDATES_BPS))
        result = self._run_detect(mock_can)
        self.assertIsNone(result.bitrate)
        self.assertIn("could not find a clean bitrate", result.message.lower())

    def test_probe_frame_id_is_low_priority(self) -> None:
        self.assertEqual(PROBE_FRAME_ID, 0x7FF)


if __name__ == "__main__":
    unittest.main()
