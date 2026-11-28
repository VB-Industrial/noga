import math
from dataclasses import replace

import pytest

from leg import Leg, SafetyConfig, SafetyError, UnsupportedOperation
from leg.actuators.mock import MockMotor
from leg.control.loop import periodic
from leg.sensors.contact import MockContactSensor
from leg.sensors.imu import MockIMU, MountedIMU
from leg.state import IMUState, Reading


class Clock:
    def __init__(self):
        self.now = 10.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


@pytest.fixture
def rig():
    clock = Clock()
    motor = MockMotor(clock=clock)
    leg = Leg(motor=motor, clock=clock)
    return clock, motor, leg


def test_explicit_backend_and_no_global_devices():
    assert Leg().config.imu["prosthetic_thigh"]["backend"] == "bno055_uart"
    with Leg("configs/example.yaml") as a, Leg("configs/example.yaml") as b:
        a.enable()
        assert a.motor.enabled and not b.motor.enabled
        state = b.update()
        assert state.contact.contact.value is None
        assert not state.contact.contact.valid
        assert state.prosthetic_thigh.orientation.valid
        assert state.healthy_thigh.orientation.valid
        assert not state.safety.armed


def test_missing_imus_are_unknown(rig):
    _, _, leg = rig
    with leg:
        state = leg.update()
        assert state.prosthetic_thigh.orientation.value is None
        assert not state.safety.faulted


def test_sensor_failure_is_reported_and_blocks_motion(rig):
    _, motor, leg = rig

    class Broken:
        def open(self):
            pass

        def close(self):
            pass

        def read(self):
            raise OSError("sensor disconnected")

    leg.imu.prosthetic_thigh = Broken()
    with leg:
        assert "sensor disconnected" in leg.update().prosthetic_thigh.errors[0]
        with pytest.raises(SafetyError):
            leg.enable()
        assert not motor.enabled


def test_required_imu_staleness():
    clock = Clock()
    imu = MockIMU(clock=clock)
    motor = MockMotor(clock=clock)
    with Leg(
        motor=motor,
        clock=clock,
        prosthetic_thigh=imu,
        healthy_thigh=imu,
        safety=SafetyConfig(require_imus=True),
    ) as leg:
        leg.enable()
        imu.freeze = True
        clock.sleep(0.11)
        assert leg.update().safety.faulted
        assert not motor.enabled


@pytest.mark.parametrize(
    "mode,value",
    [
        ("position", 1),
        ("velocity", 2),
        ("current", 1),
        ("torque", 2),
        ("position", math.nan),
        ("velocity", math.inf),
        ("current", -math.inf),
    ],
)
def test_rejected_command_disables_and_latches(rig, mode, value):
    _, motor, leg = rig
    with leg:
        leg.enable()
        with pytest.raises(SafetyError):
            getattr(leg, "set_" + mode)(value)
        assert not motor.enabled
        with pytest.raises(SafetyError):
            leg.enable()
        leg.reset_fault()
        leg.enable()
        assert motor.enabled


def test_command_and_measured_limits(rig):
    _, motor, leg = rig
    with leg:
        leg.enable()
        leg.set_position(0.1)
        leg.set_velocity(0.1)
        leg.set_current(0.1)
        leg.set_torque(0.1)
        assert leg.update().command.mode == "torque"
        motor.current = 0.6
        assert leg.update().safety.faulted
        assert not motor.enabled


def test_stale_telemetry_and_clock_domains(rig):
    clock, motor, leg = rig
    with leg:
        leg.enable()
        motor.freeze = True
        timestamp = leg.update().motor.position.timestamp
        clock.sleep(0.11)
        state = leg.update()
        assert state.motor.position.timestamp == timestamp
        assert state.safety.faulted
        assert not motor.enabled
    assert not Reading(1.0, clock() + 1, True).fresh(clock(), 0.1)
    assert not Reading(1.0, None, True, 2000000.0).fresh(clock(), 0.1)


def test_command_watchdog_on_update(rig):
    clock, motor, leg = rig
    with leg:
        leg.enable()
        clock.sleep(0.26)
        assert "command timeout" in leg.update().safety.reasons
        assert not motor.enabled


def test_can_loss_latches_no_reenable(rig):
    _, motor, leg = rig
    with leg:
        leg.enable()
        motor.connected = False
        assert leg.update().safety.faulted
        assert not motor.enabled
        motor.connected = True
        with pytest.raises(SafetyError):
            leg.enable()
        leg.reset_fault()
        assert not motor.enabled


def test_exception_cleanup_and_failed_stop_still_disables(rig):
    _, motor, leg = rig
    with pytest.raises(ValueError, match="algorithm"):
        with leg:
            leg.enable()
            raise ValueError("algorithm")
    assert not motor.enabled and not motor.opened
    motor.fail_stop = True
    with pytest.raises(ExceptionGroup):
        with leg:
            leg.reset_fault()
            leg.enable()
    assert not motor.enabled and not motor.opened


def test_cleanup_keeps_original_exception(rig):
    _, motor, leg = rig
    with pytest.raises(KeyboardInterrupt) as error:
        with leg:
            motor.fail_stop = motor.fail_disable = True
            raise KeyboardInterrupt()
    assert error.value.__notes__
    assert not motor.opened


def test_partial_open_closes_all_devices(rig):
    _, motor, leg = rig

    class Broken(MockIMU):
        closed = False

        def open(self):
            raise OSError("open failed")

        def close(self):
            self.closed = True

    broken = Broken()
    leg.imu.prosthetic_thigh = broken
    with pytest.raises(OSError):
        with leg:
            pass
    assert broken.closed and not motor.opened


def test_contact_mock_distinguishes_unknown_false():
    assert MockContactSensor(False).read().contact.value is False
    assert MockContactSensor(None).read().contact.valid is False


def test_mounting_rotation_and_timestamps():
    class Sensor(MockIMU):
        def read(self):
            return replace(super().read(), angular_velocity=Reading((1.0, 0.0, 0.0), 10, True))

    angle = math.pi / 2
    device = MountedIMU(Sensor(), (math.cos(angle / 2), 0, 0, math.sin(angle / 2)))
    sample = device.read()
    assert sample.angular_velocity.value == pytest.approx((0, 1, 0))
    assert sample.angular_velocity.timestamp == 10
    assert sample.orientation.value == pytest.approx((math.sqrt(0.5), 0, 0, -math.sqrt(0.5)))
    with pytest.raises(ValueError):
        MountedIMU(Sensor(), (0, 0, 0, 0))


def test_invalid_quaternion_is_invalid_reading():
    class Sensor(MockIMU):
        def read(self):
            return IMUState(orientation=Reading((0, 0, 0, 0), 10, True))

    assert not MountedIMU(Sensor()).read().orientation.valid


def test_loop_includes_user_body_and_skips_deadlines(rig):
    clock, motor, leg = rig
    with leg:
        leg.enable()
        loop = periodic(leg, 100, clock=clock, sleep=clock.sleep)
        first = next(loop)
        clock.sleep(0.025)
        second = next(loop)
        assert first.loop.iteration == 0
        assert second.loop.previous_iteration_s == pytest.approx(0.025)
        assert second.loop.missed_deadlines == 2
        assert second.loop.actual_rate_hz == pytest.approx(1 / 0.03)
        loop.close()
        assert not motor.enabled


@pytest.mark.parametrize(
    "kwargs",
    [
        {"telemetry_max_age_s": math.nan},
        {"max_current": 0},
        {"min_position": 1, "max_position": 0},
        {"require_current": "false"},
    ],
)
def test_invalid_config(kwargs):
    with pytest.raises(ValueError):
        SafetyConfig(**kwargs)


def test_unsupported_is_explicit(rig):
    with rig[2] as leg:
        with pytest.raises(UnsupportedOperation):
            leg.set_pd(1, 1)
        with pytest.raises(SafetyError):
            leg.move(1)


def test_servo_validation_and_move_shutdown(rig, monkeypatch):
    clock, motor, leg = rig
    monkeypatch.setattr(leg, "loop", lambda rate_hz: periodic(
        leg, rate_hz, clock=clock, sleep=clock.sleep))
    with leg:
        leg.enable()
        leg.set_servo(angle=0.02, velocity=0, kp=1, kd=0.1)
        assert motor.target == 0.02
        leg.move(0.03, duration=0.5)
        assert motor.target == pytest.approx(0.03)
        assert not motor.enabled
        leg.enable()
        with pytest.raises(ValueError):
            leg.set_servo(angle=0, kp=-1, kd=0)
        assert not motor.enabled


def test_move_rejects_fast_reference_and_disables(rig):
    with rig[2] as leg:
        leg.enable()
        with pytest.raises(ValueError, match="velocity"):
            leg.move(0.4, duration=0.01)
        assert not rig[1].enabled


def test_position_is_autonomous_and_streaming_modes_still_timeout(rig):
    clock, motor, leg = rig
    with leg:
        leg.enable()
        leg.set_position(0.1)
        clock.sleep(1)
        assert not leg.update().safety.faulted
        assert motor.enabled
        leg.set_current(0)
        clock.sleep(0.3)
        assert "command timeout" in leg.update().safety.reasons
        assert not motor.enabled
