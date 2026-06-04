from __future__ import annotations

import argparse
import sys

from .bus_load import LoadTargetRegistry
from .config import load_config
from .simulator import SimulatorStatus, VehicleCanSimulator


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Vehicle CAN simulator for Kvaser CAN interfaces.")
    parser.add_argument("--config", help="Path to sim.yaml.")
    parser.add_argument("--channel", type=int, help="Legacy alias for --can1-channel.")
    parser.add_argument("--bitrate", type=int, help="Legacy alias for --can1-bitrate.")
    parser.add_argument("--can1-channel", type=int, help="Kvaser channel number for CAN1.")
    parser.add_argument("--can2-channel", type=int, help="Kvaser channel number for CAN2.")
    parser.add_argument("--can1-bitrate", type=int, help="Nominal bitrate for CAN1, for example 500000.")
    parser.add_argument("--can2-bitrate", type=int, help="Bitrate for CAN2, for example 500000.")
    parser.add_argument(
        "--can2-demo",
        action="store_true",
        help="Encode and count CAN2 messages without transmitting them to CAN hardware.",
    )
    parser.add_argument("--scenario", default=None, help="idle, urban, motorway, stop_start, fault_demo.")
    parser.add_argument("--duration", type=float, help="Run duration in seconds.")
    parser.add_argument("--dry-run", action="store_true", help="Encode messages without sending to CAN hardware.")
    parser.add_argument(
        "--can1-target-load",
        type=float,
        default=0.0,
        metavar="PCT",
        help="Regulate CAN1 bus load toward PCT (0-100). 0 = DBC schedule only.",
    )
    parser.add_argument(
        "--can2-target-load",
        type=float,
        default=0.0,
        metavar="PCT",
        help="Regulate CAN2 bus load toward PCT (0-100). 0 = DBC schedule only.",
    )
    return parser


def print_status(status: SimulatorStatus) -> None:
    mode = "dry-run" if status.dry_run else "kvaser"
    state = "running" if status.running else "stopped"
    print(
        f"{status.elapsed_s:8.1f}s | {state:7s} | {mode:7s} | "
        f"{status.scenario:10s} | sent={status.messages_sent:8d} | "
        f"CAN1={status.can1_messages_sent:8d} | CAN2={status.can2_messages_sent:8d} | "
        f"CAN1 health={status.can1_health or '-'} | CAN2 health={status.can2_health or '-'} | "
        f"CAN1 load={status.can1_bus_load_percent:5.1f}% | CAN2 load={status.can2_bus_load_percent:5.1f}% | "
        f"speed={status.vehicle_speed:6.1f} km/h | rpm={status.engine_speed:6.0f}"
    )
    if status.last_error:
        print(f"Last error: {status.last_error}", file=sys.stderr)


def _network_overrides(**values: int | None) -> dict[str, int]:
    return {name: value for name, value in values.items() if value is not None}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = load_config(args.config)
    simulator = VehicleCanSimulator(config)
    load_targets = LoadTargetRegistry()
    load_targets.set("CAN1", args.can1_target_load)
    load_targets.set("CAN2", args.can2_target_load)

    try:
        simulator.run(
            scenario=args.scenario,
            dry_run=True if args.dry_run else None,
            channel=args.channel,
            bitrate=args.bitrate,
            network_channels=_network_overrides(CAN1=args.can1_channel, CAN2=args.can2_channel),
            network_bitrates=_network_overrides(CAN1=args.can1_bitrate, CAN2=args.can2_bitrate),
            dry_run_networks={"CAN2"} if args.can2_demo else None,
            duration_s=args.duration,
            status_callback=print_status,
            load_targets=load_targets,
        )
    except KeyboardInterrupt:
        print("\nStopped by user.")
    except Exception as exc:
        print(f"Simulator failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
