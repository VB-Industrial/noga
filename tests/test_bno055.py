import math
import struct
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from leg import Leg
from leg.interfaces import DeviceError
from leg.sensors.imu import MountedIMU, quaternion_to_rpy
from leg.sensors.imu.bno055 import BNO055UART


def sensor():
    return SimpleNamespace(
        _read_register=lambda register, length: struct.pack(
            "<3h3h3h3h4h3h", 0, 0, 981, 0, 0, 0, 16, 32, 48, 0, 0, 0, 32760, 0, 0, 0, 100, 200, 300
        ),
        gyro=(0.1, 0.2, 0.3),
        linear_acceleration=(1.0, 2.0, 3.0),
        acceleration=(0.0, 0.0, 9.81),
        calibration_status=(0, 3, 1, 0),
    )


def test_raw_quaternion_and_si_values_preserved():
    imu = BNO055UART("fake")
    state = imu._sample(sensor(), SimpleNamespace())
    assert state.orientation.value == (32760 / 16384, 0, 0, 0)  # deliberately not normalized
    assert state.rpy.value == (0, 0, 0)
    assert state.rpy.timestamp == state.orientation.timestamp
    assert state.angular_velocity.value == pytest.approx(tuple(math.radians(v) for v in (1, 2, 3)))
    assert state.linear_acceleration.value == (1, 2, 3)
    assert state.raw_acceleration.value == (0, 0, 9.81)
    assert state.raw_acceleration.timestamp == state.orientation.timestamp
    assert state.calibration == (0, 3, 1, 0)
    assert not state.errors


def test_bad_sample_keeps_old_timestamp_and_invalidates_orientation_and_rpy():
    imu = BNO055UART("fake")
    imu._latest = imu._sample(sensor(), SimpleNamespace())
    old = imu.read()
    bad = sensor()
    bad._read_register = lambda register, length: bytes(38)
    state = imu._sample(bad, SimpleNamespace(reset_input_buffer=lambda: None))
    assert not state.orientation.valid and not state.rpy.valid
    assert state.orientation.timestamp == old.orientation.timestamp
    assert state.rpy.timestamp == old.rpy.timestamp
    assert state.orientation.value == old.orientation.value
    assert not state.angular_velocity.valid
    assert state.errors


@pytest.mark.parametrize("axis", range(3))
def test_rpy_single_axis_rotations(axis):
    q = [math.cos(0.3), 0, 0, 0]
    q[axis + 1] = math.sin(0.3)
    expected = [0, 0, 0]
    expected[axis] = 0.6
    assert quaternion_to_rpy(q) == pytest.approx(expected)


def test_leg_default_preserves_sensor_frame_and_mounting_is_explicit():
    leg = Leg("configs/imu_usb.yaml")
    assert isinstance(leg.imu.prosthetic_thigh, BNO055UART)
    leg.config.imu["prosthetic_thigh"]["sensor_to_thigh"] = [1, 0, 0, 0]
    mounted_leg = Leg(leg.config)
    assert isinstance(mounted_leg.imu.prosthetic_thigh, MountedIMU)


def test_injected_bno055_is_not_normalized_by_mounting_wrapper():
    imu = BNO055UART("fake")
    from leg.actuators.mock import MockMotor

    leg = Leg(motor=MockMotor(), prosthetic_thigh=imu)
    assert leg.imu.prosthetic_thigh is imu


def test_mounting_updates_rpy_to_match_orientation():
    imu = BNO055UART("fake")
    imu._latest = imu._sample(sensor(), SimpleNamespace())
    state = MountedIMU(imu, (math.cos(0.2), 0, 0, math.sin(0.2))).read()
    assert state.rpy.value == pytest.approx((0, 0, -0.4))


def test_background_lifecycle_and_cached_reads(monkeypatch):
    closed = []

    class Port:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            closed.append(True)

    monkeypatch.setitem(sys.modules, "serial", SimpleNamespace(Serial=Port))
    monkeypatch.setattr("leg.sensors.imu.bno055._make_sensor", lambda uart: sensor())
    imu = BNO055UART("fake", rate_hz=0.1)
    try:
        imu.open()
        assert imu.read().orientation.valid
        assert imu.read() is imu.read()
        with pytest.raises(DeviceError, match="already open"):
            imu.open()
    finally:
        imu.close()
    assert closed == [True]
    imu.close()


def test_open_failure_is_reported_and_thread_cleaned_up(monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("port absent")

    monkeypatch.setitem(sys.modules, "serial", SimpleNamespace(Serial=fail))
    monkeypatch.setitem(sys.modules, "adafruit_bno055", SimpleNamespace())
    imu = BNO055UART("missing")
    with pytest.raises(DeviceError, match="port absent"):
        imu.open()
    assert imu._thread is None


@pytest.mark.parametrize("count", (0, 2))
def test_automatic_port_selection_rejects_absent_or_ambiguous_imu(monkeypatch, count):
    monkeypatch.setattr(Path, "glob", lambda *args: [Path(f"imu{i}") for i in range(count)])
    with pytest.raises(DeviceError, match=f"found {count}"):
        Leg().imu.prosthetic_thigh.open()


def test_full_block_each_poll_and_calibration_only_once_a_second(monkeypatch):
    import leg.sensors.imu.bno055 as module

    clock = [10.0]
    monkeypatch.setattr(module.time, "monotonic", lambda: clock[0])
    calls = []
    base = sensor()

    class Sensor:
        def _read_register(self, register, length):
            calls.append((register, length))
            return base._read_register(register, length)

        @property
        def calibration_status(self):
            calls.append("calibration")
            return (0, 3, 1, 0)

    imu = BNO055UART("fake")
    for now in (10.0, 10.02, 10.04, 11.01):
        clock[0] = now
        imu._latest = imu._sample(Sensor(), SimpleNamespace())
    assert calls.count((8, 38)) == 4
    assert calls.count("calibration") == 2
    assert imu.read().raw_acceleration.timestamp == 11.01


def native_sensor(monkeypatch, responses):
    from leg.sensors.imu.bno055 import _make_sensor

    class Base:
        def __init__(self, uart):
            self._uart = uart

    writes = []
    uart = SimpleNamespace(
        read=lambda length: responses.pop(0),
        write=lambda data: writes.append(data),
        reset_input_buffer=lambda: None,
    )
    monkeypatch.setitem(sys.modules, "adafruit_bno055", SimpleNamespace(BNO055_UART=Base))
    return _make_sensor(uart), writes


def test_uart_retries_short_error_then_reads_complete_block(monkeypatch):
    payload = bytes(range(38))
    device, writes = native_sensor(monkeypatch, [b"\xee\x07", b"\xbb\x26", payload])
    assert device._read_register(8, 38) == payload
    assert writes == [b"\xaa\x01\x08\x26"] * 2


def test_uart_rejects_incomplete_payload_and_bounds_retries(monkeypatch):
    device, writes = native_sensor(monkeypatch, [b"\xbb\x26", b"short"] * 3)
    with pytest.raises(OSError, match="incomplete payload"):
        device._read_register(8, 38)
    assert len(writes) == 3


def test_uart_write_requires_success_ack(monkeypatch):
    device, writes = native_sensor(monkeypatch, [b"\xee\x07", b"\xee\x01"])
    device._write_register(0x3D, 12)
    assert writes == [b"\xaa\x00\x3d\x01\x0c"] * 2
