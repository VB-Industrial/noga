"""IMU mounting rotation; no sensor fusion or assumptions about Bosch model."""

import math
import time
from dataclasses import replace

from ...state import IMUState, Reading


def normalized(q):
    if len(q) != 4 or not all(isinstance(x, (int, float)) and math.isfinite(x) for x in q):
        raise ValueError("Quaternion must contain four finite w,x,y,z values")
    norm = math.sqrt(sum(x * x for x in q))
    if norm < 1e-12:
        raise ValueError("Zero quaternion")
    return tuple(x / norm for x in q)


def conjugate(q):
    return (q[0], -q[1], -q[2], -q[3])


def multiply(a, b):
    w, x, y, z = a
    s, u, v, t = b
    return (
        w * s - x * u - y * v - z * t,
        w * u + x * s + y * t - z * v,
        w * v - x * t + y * s + z * u,
        w * t + x * v - y * u + z * s,
    )


def rotate(q, vector):
    return multiply(multiply(q, (0.0, *vector)), conjugate(q))[1:]


def quaternion_to_rpy(q):
    """ZYX yaw-pitch-roll decomposition; output roll,pitch,yaw in radians.

    Normalize a local copy for conversion; never modify the source quaternion.
    Euler angles have the usual singularity at pitch +/- pi/2.
    """
    w, x, y, z = normalized(q)
    return (
        math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y)),
        math.asin(max(-1.0, min(1.0, 2 * (w * y - z * x)))),
        math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z)),
    )


class NullIMU:
    def open(self):
        pass

    def read(self):
        return IMUState()

    def close(self):
        pass


class MockIMU(NullIMU):
    def __init__(self, *, clock=time.monotonic):
        self.clock = clock
        self.freeze = False
        self.valid = True
        self._cached = IMUState()

    def read(self):
        if self.freeze:
            return self._cached
        now = self.clock()
        self._cached = IMUState(
            orientation=Reading((1.0, 0.0, 0.0, 0.0), now, self.valid),
            angular_velocity=Reading((0.0, 0.0, 0.0), now, self.valid),
            linear_acceleration=Reading((0.0, 0.0, 0.0), now, self.valid),
            raw_acceleration=Reading((0.0, 0.0, 9.80665), now, self.valid),
            calibration=(3, 3, 3, 3),
        )
        return self._cached


class MountedIMU:
    def __init__(self, sensor, sensor_to_thigh=(1.0, 0.0, 0.0, 0.0)):
        self.sensor = sensor
        self.sensor_to_thigh = normalized(sensor_to_thigh)

    def open(self):
        self.sensor.open()

    def read(self):
        state = self.sensor.read()

        def transform(reading, fn):
            if not reading.valid or reading.value is None:
                return reading
            try:
                value = fn(reading.value)
                if not all(math.isfinite(x) for x in value):
                    raise ValueError("Non-finite IMU measurement")
                return replace(reading, value=value)
            except (ValueError, TypeError, IndexError):
                return replace(reading, valid=False)

        # q_WS * q_ST = q_WT, where q_ST is inverse of sensor->thigh.
        mounted = replace(
            state,
            orientation=transform(
                state.orientation,
                lambda q: normalized(multiply(normalized(q), conjugate(self.sensor_to_thigh))),
            ),
            angular_velocity=transform(
                state.angular_velocity, lambda v: rotate(self.sensor_to_thigh, v)
            ),
            linear_acceleration=transform(
                state.linear_acceleration, lambda v: rotate(self.sensor_to_thigh, v)
            ),
            raw_acceleration=transform(
                state.raw_acceleration, lambda v: rotate(self.sensor_to_thigh, v)
            ),
        )
        if state.rpy.value is not None:
            mounted = replace(mounted, rpy=transform(mounted.orientation, quaternion_to_rpy))
        return mounted

    def close(self):
        self.sensor.close()
