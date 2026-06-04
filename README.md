# CAN Vehicle Simulator

Lightweight Windows CAN simulator for sending realistic fake vehicle data through Kvaser CAN interfaces. It includes 10 DBC files split across CAN1 and CAN2, with powertrain and transmission on a CAN FD CAN2 bus for REXGEN 2 checks.

The app is intentionally not a CAN trace tool. It does not record raw frames, display frame tables, or buffer traffic. It only shows small live counters and a few simulated values so it stays responsive.

## Quick Start

1. Install the Kvaser Windows driver package and confirm the Leaf is visible in Kvaser Device Guide.
2. Install Python 3.10 or newer.
3. Install dependencies:

```powershell
python -m pip install -r requirements.txt
```

4. Test without hardware:

```powershell
python .\run_sim.py --dry-run --duration 10
```

5. Run the GUI:

```powershell
python .\run_gui.py
```

The GUI automatically checks for Kvaser hardware when it opens. If it finds a physical Kvaser U100, it selects that as CAN2. If only virtual channels are detected, it leaves dry-run enabled.

6. Run against CAN1 on Kvaser channel 0 and CAN2 on Kvaser channel 1:

```powershell
python .\run_sim.py --can1-channel 0 --can2-channel 1 --can1-bitrate 500000 --can2-bitrate 500000 --can2-data-bitrate 2000000
```

## Build The EXE

```powershell
.\packaging\build_exe.ps1
```

The output will be:

```text
dist\CANVehicleSim\CANVehicleSim.exe
```

## REXGEN 2 Setup

Import the 10 DBC files from `dbc/` into the REXGEN 2 configuration. Each filename ends with its target network:

- `powertrain_CAN2.dbc` and `transmission_CAN2.dbc` are on CAN2.
- All other `*_CAN1.dbc` files are on CAN1.

Default CAN1 settings:

- Classical CAN
- 500 kbit/s
- Standard 11-bit identifiers

Default CAN2 settings:

- CAN FD
- 500 kbit/s arbitration phase
- 2 Mbit/s data phase
- Standard 11-bit identifiers

Make sure both CAN networks have suitable termination for the setup. If you are connecting only the Kvaser interface and REXGEN 2 on a bus, you typically need termination at both ends of that bus.

## Scenarios

The simulator supports these scenario names:

- `idle`
- `urban`
- `motorway`
- `stop_start`
- `fault_demo`

The generated values fluctuate smoothly and keep key relationships realistic: wheel speeds follow vehicle speed, RPM follows speed and gear, temperatures warm up gradually, and ADAS/object values move plausibly.

## Validation

Validate the DBC files and message ID uniqueness:

```powershell
python scripts\validate_dbcs.py
```

If `cantools` is installed, the validator also performs full DBC parsing.
