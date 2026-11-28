from math import isfinite

from .state import SafetyState


class SafetyError(RuntimeError):
    pass


class Safety:
    def __init__(self, config):
        self.config = config
        self.armed = False
        self.reasons = []

    @property
    def state(self):
        return SafetyState(self.armed, bool(self.reasons), tuple(self.reasons))

    def latch(self, reason):
        if reason not in self.reasons:
            self.reasons.append(reason)
        self.armed = False

    def check(self, now, motor, imus, last_command):
        cfg = self.config
        found = list(motor.errors)
        autonomous_position = last_command is not None and last_command.mode == "position"
        fields = [
            ("position", motor.position, cfg.min_position, cfg.max_position, True),
            ("velocity", motor.velocity, -cfg.max_velocity, cfg.max_velocity, True),
            ("current", motor.current, -cfg.max_current, cfg.max_current, cfg.require_current),
            ("torque", motor.torque, -cfg.max_torque, cfg.max_torque, False),
            ("temperature_mcu", motor.temperature_mcu, 0, cfg.max_temperature_k, False),
            ("temperature_stator", motor.temperature_stator, 0, cfg.max_temperature_k, False),
        ]
        for name, sample, lower, upper, required in fields:
            if required or sample.value is not None:
                if not sample.fresh(now, cfg.telemetry_max_age_s):
                    found.append(f"{name}: stale or invalid")
                elif not isfinite(sample.value) or (
                    not (autonomous_position and name == "velocity")
                    and not lower <= sample.value <= upper
                ):
                    found.append(f"{name}: outside limits")
        if not motor.enabled.fresh(now, cfg.telemetry_max_age_s):
            found.append("enabled: stale or invalid")
        elif motor.enabled.value and not self.armed:
            found.append("drive enabled without permission")
        elif self.armed and not motor.enabled.value:
            found.append("drive unexpectedly disabled")
        for name, imu in imus.items():
            found.extend(f"{name}: {e}" for e in imu.errors)
            if cfg.require_imus:
                for field in ("orientation", "angular_velocity", "linear_acceleration"):
                    s = getattr(imu, field)
                    if not s.fresh(now, cfg.telemetry_max_age_s):
                        found.append(f"{name}.{field}: stale or invalid")
                    elif not all(isfinite(x) for x in s.value):
                        found.append(f"{name}.{field}: non-finite")
        if self.armed and not autonomous_position and (
            last_command is None or now - last_command.timestamp > cfg.command_timeout_s
        ):
            found.append("command timeout")
        for reason in found:
            self.latch(reason)
        return bool(found)

    def validate_command(self, mode, value):
        if not self.armed or self.reasons:
            detail = ": " + "; ".join(self.reasons) if self.reasons else ""
            raise SafetyError("Motion requires explicit enable and cleared faults" + detail)
        cfg = self.config
        limits = {
            "position": (cfg.min_position, cfg.max_position),
            "velocity": (-cfg.max_velocity, cfg.max_velocity),
            "current": (-cfg.max_current, cfg.max_current),
            "torque": (-cfg.max_torque, cfg.max_torque),
        }
        low, high = limits[mode]
        if isinstance(value, bool) or not isfinite(value) or not low <= value <= high:
            raise SafetyError(f"{mode} command must be finite within [{low}, {high}]")
