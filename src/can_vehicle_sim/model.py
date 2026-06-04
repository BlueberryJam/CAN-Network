from __future__ import annotations

import math
from dataclasses import dataclass, field


SCENARIO_IDS = {
    "idle": 1,
    "urban": 2,
    "motorway": 3,
    "stop_start": 4,
    "fault_demo": 5,
}


def clamp(value: float, minimum: float | None, maximum: float | None) -> float:
    if minimum is not None:
        value = max(value, minimum)
    if maximum is not None:
        value = min(value, maximum)
    return value


@dataclass
class VehicleModel:
    scenario: str = "urban"
    seed: int = 42
    odometer_km: float = 48125.0
    trip_km: float = 18.4
    heartbeat: int = 0
    ignition_cycles: int = 1240
    previous_t: float = 0.0
    values: dict[str, float] = field(default_factory=dict)

    def update(self, t: float) -> None:
        dt = max(0.0, t - self.previous_t)
        self.previous_t = t

        speed = self._speed(t)
        engine_running = 1 if self.scenario != "idle" or math.sin(t / 7.0) > -0.9 else 0
        gear = self._gear(speed)
        rpm = self._rpm(speed, gear, t) if engine_running else 0.0
        brake = self._brake_pressure(t)
        throttle = self._throttle(speed, t, brake)
        ambient = 14.0 + 6.0 * math.sin(t / 120.0)
        coolant = 28.0 + min(65.0, t * 0.06) + 2.5 * math.sin(t / 35.0)
        oil = 25.0 + min(75.0, t * 0.05) + 2.0 * math.sin(t / 42.0)
        steering = 18.0 * math.sin(t / 3.7) + 4.0 * math.sin(t / 1.9)
        yaw = steering * max(speed, 1.0) / 240.0
        lateral = yaw * speed / 360.0
        fault_mode = self.scenario == "fault_demo"

        self.odometer_km += speed * dt / 3600.0
        self.trip_km += speed * dt / 3600.0
        self.heartbeat = (self.heartbeat + 1) % 65536

        wheel_noise = [
            0.12 * math.sin(t * 2.1),
            0.10 * math.sin(t * 2.0 + 0.7),
            0.08 * math.sin(t * 1.8 + 1.4),
            0.09 * math.sin(t * 1.9 + 2.1),
        ]
        lead_distance = max(8.0, 45.0 + 20.0 * math.sin(t / 12.0) - speed * 0.08)

        self.values = {
            "VehicleSpeed": speed,
            "EngineSpeed": rpm,
            "EngineTorque": -20.0 + throttle * 5.8 - brake * 0.7,
            "ThrottlePosition": throttle,
            "AcceleratorPedal": min(100.0, throttle * 1.08),
            "EngineLoad": min(100.0, throttle * 0.9 + speed * 0.15),
            "EngineRunning": engine_running,
            "CoolantTemp": coolant,
            "OilTemp": oil,
            "IntakeAirTemp": ambient + 8.0 + 1.5 * math.sin(t / 14.0),
            "FuelRate": 0.7 + rpm * throttle / 95000.0,
            "ManifoldPressure": 35.0 + throttle * 1.9,
            "SelectedGear": gear,
            "ActualGear": gear,
            "GearShiftActive": 1 if abs(math.sin(t / 9.0)) > 0.97 and speed > 15 else 0,
            "ClutchSlip": 4.0 + (18.0 if speed < 8 and throttle > 10 else 0.0),
            "TorqueConverterLockup": 1 if speed > 55 else 0,
            "TransmissionMode": 1,
            "TransmissionOilTemp": 30.0 + min(55.0, t * 0.035) + speed * 0.05,
            "GearboxInputSpeed": rpm * 0.92,
            "GearboxOutputSpeed": speed * 38.0,
            "ShiftRequest": 1 if gear < self._gear(speed + 15.0) else 0,
            "WheelSpeedFL": speed + wheel_noise[0],
            "WheelSpeedFR": speed + wheel_noise[1],
            "WheelSpeedRL": speed + wheel_noise[2],
            "WheelSpeedRR": speed + wheel_noise[3],
            "BrakePressure": brake,
            "SteeringAngle": steering,
            "YawRate": yaw,
            "LateralAcceleration": lateral,
            "DoorOpenFL": 0,
            "DoorOpenFR": 0,
            "DoorOpenRL": 0,
            "DoorOpenRR": 0,
            "TrunkOpen": 0,
            "HoodOpen": 0,
            "CentralLockState": 1 if speed > 5 else 0,
            "SeatbeltDriver": 1,
            "SeatbeltPassenger": 1,
            "WindowPositionFL": 0,
            "WindowPositionFR": 0,
            "HeadlampState": 2 if ambient < 12 else 1,
            "IndicatorLeft": 1 if math.sin(t / 11.0) > 0.92 else 0,
            "IndicatorRight": 1 if math.sin(t / 13.0) < -0.92 else 0,
            "BrakeLight": 1 if brake > 5 else 0,
            "ReverseLight": 0,
            "WiperState": 1 if math.sin(t / 60.0) > 0.75 else 0,
            "RainIntensity": max(0.0, 35.0 * math.sin(t / 60.0)),
            "AmbientLightLevel": 15000.0 + 9000.0 * math.sin(t / 180.0),
            "CabinTempFront": 21.0 + 1.2 * math.sin(t / 50.0),
            "CabinTempRear": 21.5 + 1.1 * math.sin(t / 55.0),
            "AmbientTemp": ambient,
            "SetTempDriver": 21.0,
            "SetTempPassenger": 21.5,
            "SolarLoad": 45.0 + 30.0 * math.sin(t / 100.0),
            "FanSpeed": 35.0 + 10.0 * math.sin(t / 24.0),
            "CompressorLoad": max(0.0, 30.0 + ambient * 1.2),
            "VentMode": 2,
            "RecirculationActive": 0,
            "DefrostActive": 0,
            "BlowerVoltage": 12.2 + 0.2 * math.sin(t / 8.0),
            "BatteryVoltage12V": 14.2 if engine_running else 12.4,
            "BatteryCurrent12V": 22.0 + 8.0 * math.sin(t / 13.0) if engine_running else -8.0,
            "BatterySoc12V": 78.0 + 1.5 * math.sin(t / 300.0),
            "AlternatorLoad": 30.0 + throttle * 0.25,
            "ChargingActive": engine_running,
            "ElectricalLoad": 620.0 + 180.0 * math.sin(t / 18.0),
            "BatteryTemp12V": ambient + 5.0,
            "StarterRequest": 0,
            "LowVoltageWarning": 1 if fault_mode and math.sin(t / 15.0) > 0.7 else 0,
            "EnergySavingMode": 1 if fault_mode and math.sin(t / 30.0) > 0.6 else 0,
            "CruiseEnabled": 1 if self.scenario == "motorway" else 0,
            "CruiseSetSpeed": 112.0 if self.scenario == "motorway" else 0.0,
            "LeadObjectDistance": lead_distance,
            "LeadObjectRelSpeed": 4.0 * math.sin(t / 8.0),
            "LaneAssistAvailable": 1 if speed > 40 else 0,
            "LaneOffset": 0.22 * math.sin(t / 4.5),
            "LeftLaneConfidence": 85.0 if speed > 30 else 55.0,
            "RightLaneConfidence": 82.0 if speed > 30 else 52.0,
            "BlindSpotLeft": 1 if speed > 40 and math.sin(t / 17.0) > 0.85 else 0,
            "BlindSpotRight": 1 if speed > 40 and math.sin(t / 19.0) < -0.85 else 0,
            "Odometer": self.odometer_km,
            "TripDistance": self.trip_km,
            "OutsideTempDisplay": ambient,
            "MediaSource": 2,
            "VolumeLevel": 28.0 + 5.0 * math.sin(t / 40.0),
            "NavigationActive": 1,
            "PhoneConnected": 1,
            "ScreenBrightness": 70.0,
            "PowertrainWarning": 1 if fault_mode and math.sin(t / 20.0) > 0.65 else 0,
            "ChassisWarning": 0,
            "BodyWarning": 0,
            "BatteryWarning": 1 if fault_mode and math.sin(t / 15.0) > 0.7 else 0,
            "DiagnosticSession": 1,
            "FaultCodeCount": 2 if fault_mode else 0,
            "NetworkLoadEstimate": 18.0,
            "IgnitionCycles": self.ignition_cycles,
            "UptimeSeconds": int(t),
            "CommunicationErrorCount": 0,
            "IgnitionMode": 4 if engine_running else 2,
            "VehicleMode": SCENARIO_IDS.get(self.scenario, 2),
            "ParkingBrakeActive": 1 if speed < 0.5 and self.scenario == "idle" else 0,
            "DriveReady": engine_running,
            "RoadGradient": 2.5 * math.sin(t / 80.0),
            "GatewayHeartbeat": self.heartbeat,
            "SimTimeSeconds": int(t),
            "ScenarioId": SCENARIO_IDS.get(self.scenario, 2),
        }

    def signal_value(self, signal: object) -> int | float:
        name = signal.name
        value = self.values.get(name, 0.0)
        return clamp(value, signal.minimum, signal.maximum)

    def _speed(self, t: float) -> float:
        if self.scenario == "idle":
            return 0.0
        if self.scenario == "motorway":
            return 108.0 + 12.0 * math.sin(t / 28.0) + 2.0 * math.sin(t / 5.0)
        if self.scenario == "stop_start":
            phase = (t % 45.0) / 45.0
            if phase < 0.18:
                return 0.0
            if phase < 0.45:
                return (phase - 0.18) / 0.27 * 48.0
            if phase < 0.72:
                return 48.0
            return max(0.0, 48.0 * (1.0 - (phase - 0.72) / 0.28))
        base = 34.0 + 20.0 * math.sin(t / 18.0) + 7.0 * math.sin(t / 5.5)
        return max(0.0, base)

    def _gear(self, speed: float) -> int:
        if speed < 1:
            return 1
        if speed < 15:
            return 1
        if speed < 30:
            return 2
        if speed < 50:
            return 3
        if speed < 75:
            return 4
        if speed < 105:
            return 5
        return 6

    def _rpm(self, speed: float, gear: int, t: float) -> float:
        ratios = {1: 95, 2: 62, 3: 43, 4: 32, 5: 25, 6: 21}
        idle = 760.0 + 25.0 * math.sin(t / 2.4)
        return max(idle, speed * ratios.get(gear, 30) + idle * 0.65)

    def _brake_pressure(self, t: float) -> float:
        if self.scenario == "idle":
            return 0.0
        pressure = 0.0
        if math.sin(t / 9.0) < -0.78:
            pressure += 35.0 * abs(math.sin(t / 9.0))
        if self.scenario == "stop_start" and (t % 45.0) / 45.0 > 0.72:
            pressure += 55.0
        return min(180.0, pressure)

    def _throttle(self, speed: float, t: float, brake: float) -> float:
        if self.scenario == "idle":
            return 2.0 + 1.0 * math.sin(t / 4.0)
        demand = 18.0 + 14.0 * math.sin(t / 10.0) + speed * 0.08
        if brake > 5.0:
            demand *= 0.2
        if self.scenario == "motorway":
            demand += 8.0
        return max(0.0, min(90.0, demand))
