import time
from dataclasses import replace
from types import SimpleNamespace

from .actuators.mock import MockMotor
from .config import Config, SafetyConfig
from .control.loop import periodic
from .interfaces import UnsupportedOperation
from .safety import Safety, SafetyError
from .sensors.contact import MockContactSensor, NullContactSensor
from .sensors.imu import MockIMU, MountedIMU, NullIMU
from .state import Command, ContactState, IMUState, LegState, MotorState


class Leg:
    def __init__(
        self,
        config=None,
        *,
        motor=None,
        prosthetic_thigh=None,
        healthy_thigh=None,
        contact=None,
        safety=None,
        clock=time.monotonic,
    ):
        self.clock = clock
        if config is None and motor is None:
            config = Config.bench()
        self.config = Config.load(config) if isinstance(config, (str, bytes)) else config
        # pathlib.Path is accepted without treating an arbitrary object as a config.
        if self.config is not None and not isinstance(self.config, Config):
            self.config = Config.load(self.config)
        if motor is None:
            if self.config is None:
                raise ValueError("Supply an explicit motor or a configuration with motor.backend")
            opts = dict(self.config.motor)
            backend = opts.pop("backend")
            if backend == "mock":
                motor = MockMotor(clock=clock, **opts)
            elif backend == "ruka3":
                from .actuators.ruka3 import RUKA3Motor

                motor = RUKA3Motor(**opts)
            elif backend == "vbdrive_readonly":
                from .actuators.vbdrive import VBDriveReadOnly

                motor = VBDriveReadOnly(**opts)
            else:
                raise ValueError(f"Unsupported motor backend: {backend}")
        self.motor = motor

        def make_imu(role, supplied):
            if supplied is not None:
                from .sensors.imu.bno055 import BNO055UART

                if isinstance(supplied, BNO055UART):
                    return supplied
                return MountedIMU(supplied)
            opts = dict(self.config.imu.get(role, {}) if self.config else {})
            backend = opts.pop("backend", "null")
            mounting = opts.pop("sensor_to_thigh", (1, 0, 0, 0))
            if backend == "mock":
                device = MockIMU(clock=clock, **opts)
            elif backend == "null" and not opts:
                device = NullIMU()
            elif backend == "bno055_uart":
                from .sensors.imu.bno055 import BNO055UART

                device = BNO055UART(**opts)
                # Preserve the sensor quaternion verbatim unless mounting is explicit.
                if "sensor_to_thigh" not in self.config.imu.get(role, {}):
                    return device
            else:
                raise ValueError(f"Unsupported IMU configuration: {role}/{backend}")
            return MountedIMU(device, mounting)

        self.imu = SimpleNamespace(
            prosthetic_thigh=make_imu("prosthetic_thigh", prosthetic_thigh),
            healthy_thigh=make_imu("healthy_thigh", healthy_thigh),
        )
        if contact is None:
            opts = dict(self.config.contact if self.config else {"backend": "null"})
            backend = opts.pop("backend")
            if backend == "mock":
                contact = MockContactSensor(clock=clock, **opts)
            elif backend == "null" and not opts:
                contact = NullContactSensor()
            else:
                raise ValueError(f"Unsupported contact backend: {backend}")
        self.contact = contact
        self.safety = Safety(safety or (self.config.safety if self.config else SafetyConfig()))
        self.command = None
        self._opened = []
        self._active = False
        self.last_state = None

    @property
    def devices(self):
        return (self.motor, self.imu.prosthetic_thigh, self.imu.healthy_thigh, self.contact)

    def __enter__(self):
        if self._active:
            raise RuntimeError("Leg is already open")
        try:
            for device in self.devices:
                self._opened.append(device)
                device.open()
            self._active = True
            # Never enable at construction or on entering the context.
            return self
        except BaseException as exc:
            try:
                self.close()
            except Exception as cleanup:
                exc.add_note(f"Cleanup failed: {cleanup}")
            raise

    def __exit__(self, exc_type, exc, tb):
        if exc is not None:
            self.safety.latch(f"exception: {exc_type.__name__}")
        try:
            self.close()
        except Exception as cleanup:
            if exc is None:
                raise
            exc.add_note(f"Cleanup failed: {cleanup}")
        return False

    def _shutdown_motor(self):
        errors = []
        self.safety.armed = False
        self.command = Command(self.clock(), "disabled")
        for action in (self.motor.stop, self.motor.disable):
            try:
                action()
            except Exception as exc:
                errors.append(exc)
                self.safety.latch(f"shutdown failed: {exc}")
        if errors:
            raise ExceptionGroup("Motor shutdown failed; hardware E-stop may be required", errors)

    def close(self):
        errors = []
        try:
            if self.motor in self._opened:
                try:
                    self._shutdown_motor()
                except Exception as exc:
                    errors.append(exc)
        finally:
            for device in reversed(self._opened):
                try:
                    device.close()
                except Exception as exc:
                    errors.append(exc)
            self._opened.clear()
            self._active = False
        if errors:
            raise ExceptionGroup("Leg cleanup failed", errors)

    def update(self):
        if not self._active:
            raise RuntimeError("Use Leg as a context manager")

        def read(device, empty):
            try:
                return device.read()
            except Exception as exc:
                return replace(empty, errors=(f"{type(exc).__name__}: {exc}",))

        motor = read(self.motor, MotorState())
        imus = {
            name: read(getattr(self.imu, name), IMUState())
            for name in ("prosthetic_thigh", "healthy_thigh")
        }
        contact = read(self.contact, ContactState())
        now = self.clock()  # collection completion; each reading retains its own instant
        was_armed = self.safety.armed
        failed = self.safety.check(now, motor, imus, self.command)
        if failed and (was_armed or motor.enabled.value is True):
            self._shutdown_motor()
        state = LegState(
            now,
            motor,
            imus["prosthetic_thigh"],
            imus["healthy_thigh"],
            contact,
            self.safety.state,
            self.command,
        )
        self.last_state = state
        return state

    def reset_fault(self):
        """Explicit recovery, only while disabled and with currently healthy measurements."""
        if self.safety.armed:
            raise SafetyError("Disable before resetting faults")
        self.update()
        previous = self.safety.reasons[:]
        self.safety.reasons.clear()
        self.update()
        if self.safety.reasons:
            self.safety.reasons = list(dict.fromkeys(previous + self.safety.reasons))
            raise SafetyError("Fault cause remains present")

    def enable(self):
        self.update()
        if self.safety.reasons:
            raise SafetyError("Cannot enable: " + "; ".join(self.safety.reasons))
        if self.safety.armed:
            return
        try:
            self.motor.enable()
            self.safety.armed = True
            self.command = Command(self.clock(), "enabled")
            self.update()
            if not self.safety.armed:
                raise SafetyError("Drive did not remain enabled")
        except UnsupportedOperation:
            raise
        except Exception:
            self.safety.latch("enable failed")
            self._shutdown_motor()
            raise

    def disable(self):
        self._shutdown_motor()

    def stop(self):
        """MVP policy: stop then disable; no automatic hold or re-enable."""
        self._shutdown_motor()

    def _command(self, mode, value, *, streaming=False):
        self.update()
        try:
            self.safety.validate_command(mode, value)
            if mode == "position" and streaming:
                self.motor.set_position(value, streaming=True)
            else:
                getattr(self.motor, f"set_{mode}")(value)
            self.command = Command(self.clock(), "move" if streaming else mode, value)
        except Exception:
            self.safety.latch(f"{mode} command rejected or failed")
            self._shutdown_motor()
            raise

    def set_position(self, value):
        self._command("position", value)

    def set_velocity(self, value):
        self._command("velocity", value)

    def set_torque(self, value):
        self._command("torque", value)

    def set_current(self, value):
        self._command("current", value)

    def _get(self, name):
        sample = getattr(self.update().motor, name)
        if not sample.fresh(self.clock(), self.safety.config.telemetry_max_age_s):
            raise SafetyError(f"{name} unavailable or stale")
        return sample.value

    def get_angle(self):
        return self._get("position")

    def get_velocity(self):
        return self._get("velocity")

    def get_current(self):
        return self._get("current")

    def set_pd(self, kp, kd):
        raise UnsupportedOperation("Choose explicit native position/MIT gains after commissioning")

    def set_servo(self, *, angle, velocity=0.0, kp, kd, torque_ff=0.0):
        """Send one native drive PD command. Caller must refresh before timeout."""
        import math

        self.update()
        try:
            self.safety.validate_command("position", angle)
            self.safety.validate_command("velocity", velocity)
            self.safety.validate_command("torque", torque_ff)
            if any(isinstance(v, bool) or not math.isfinite(v) or v < 0 for v in (kp, kd)):
                raise ValueError("kp and kd must be finite and nonnegative")
            self.motor.set_servo(angle=angle, velocity=velocity, kp=kp, kd=kd, torque_ff=torque_ff)
            self.command = Command(self.clock(), "servo", angle)
        except Exception:
            self.safety.latch("servo command rejected or failed")
            self._shutdown_motor()
            raise

    def move(self, angle, *, duration=2.0, rate_hz=50):
        """Blocking smooth position reference; disable on completion or failure.

        Explicit enable is required. Completion means the reference was sent,
        not that the measured position has settled at the destination.
        """
        import math
        from contextlib import closing

        try:
            self.safety.validate_command("position", angle)
            if any(isinstance(v, bool) or not math.isfinite(v) or v <= 0
                   for v in (duration, rate_hz)):
                raise ValueError("duration and rate_hz must be finite and positive")
            if 1 / rate_hz >= self.safety.config.command_timeout_s:
                raise ValueError("move rate must refresh before command timeout")
            start = self.get_angle()
            if 1.875 * abs(angle - start) / duration > self.safety.config.max_velocity:
                raise ValueError("move reference exceeds velocity limit; increase duration")
            started = self.clock()
            with closing(self.loop(rate_hz)) as loop:
                for state in loop:
                    fraction = min(1.0, (state.timestamp - started) / duration)
                    smooth = fraction**3 * (10 - 15 * fraction + 6 * fraction**2)
                    self._command("position", start + (angle - start) * smooth, streaming=True)
                    if fraction >= 1:
                        break
        finally:
            self.stop()
        return self.update()

    def loop(self, rate_hz=100):
        return periodic(self, rate_hz, clock=self.clock)
