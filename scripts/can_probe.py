#!/usr/bin/env python3
"""
Send a few classical CAN frames on one Kvaser channel and report ACK/bus health.

Use this to test one bus at a time without the full simulator.

Example (CAN2 harness, 500 kbit/s, U100 channel 0):
  python scripts/can_probe.py --channel 0 --bitrate 500000
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

PROBE_ID = 0x7FF
PROBE_DATA = bytes([0x55, 0xAA, 0xD7, 0x00, 0x00, 0x00, 0x00, 0x00])


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe a single Kvaser CAN channel.")
    parser.add_argument("--channel", type=int, default=0, help="Kvaser channel index")
    parser.add_argument("--bitrate", type=int, default=500_000, help="Bitrate in bit/s")
    parser.add_argument("--count", type=int, default=5, help="Frames to send")
    parser.add_argument("--interface", default="kvaser", help="python-can interface name")
    args = parser.parse_args()

    try:
        import can
    except ImportError:
        print("Install python-can: python -m pip install -r requirements.txt", file=sys.stderr)
        return 1

    from can_vehicle_sim.bus_monitor import CanBusMonitor, describe_error_frame

    bus = None
    monitor = CanBusMonitor("probe")
    sent_ok = 0
    try:
        bus = can.Bus(interface=args.interface, channel=args.channel, bitrate=args.bitrate)
        print(f"Opened {args.interface} channel {args.channel} @ {args.bitrate} bit/s")
        state = getattr(getattr(bus, "state", None), "name", bus.state)
        print(f"Controller state: {state}")

        for i in range(args.count):
            msg = can.Message(arbitration_id=PROBE_ID, data=PROBE_DATA, is_extended_id=False)
            try:
                bus.send(msg, timeout=0.1)
                monitor.record_send_success()
                sent_ok += 1
                print(f"  send {i + 1}/{args.count}: OK (id=0x{PROBE_ID:X})")
            except can.CanError as exc:
                monitor.record_send_failure(exc)
                print(f"  send {i + 1}/{args.count}: FAIL — {exc}")
            monitor.poll(bus)
            time.sleep(0.15)

        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            monitor.poll(bus)
            if callable(getattr(bus, "recv", None)):
                try:
                    rx = bus.recv(timeout=0.05)
                except can.CanError:
                    rx = None
                if rx is not None and getattr(rx, "is_error_frame", False):
                    detail = describe_error_frame(
                        int(getattr(rx, "arbitration_id", 0)),
                        bytes(getattr(rx, "data", b"") or b""),
                    )
                    print(f"  RX error frame: {detail}")
            time.sleep(0.05)

        stats = None
        if callable(getattr(bus, "get_stats", None)):
            try:
                stats = bus.get_stats()
            except Exception as exc:
                print(f"  bus stats unavailable: {exc}")
        if stats is not None:
            print(
                f"  stats: tx={getattr(stats, 'tx', '?')} rx={getattr(stats, 'rx', '?')} "
                f"err_frame={getattr(stats, 'err_frame', '?')} overruns={getattr(stats, 'overruns', '?')}"
            )

        print(f"\nResult: {sent_ok}/{args.count} sends OK")
        print(f"Health: {monitor.health_label()}")
        if monitor.last_error_text():
            print(f"Detail: {monitor.last_error_text()}")

        if sent_ok == 0:
            print(
                "\nNo frames were acknowledged. Typical causes:\n"
                "  - No other node on the bus (REXGEN not running on that physical CAN)\n"
                "  - Bitrate mismatch vs the other node\n"
                "  - Wrong physical CAN port on the logger or breakout cable\n"
                "  - Missing termination or ground"
            )
            return 2
        if sent_ok < args.count:
            return 1
        return 0
    finally:
        if bus is not None:
            bus.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
