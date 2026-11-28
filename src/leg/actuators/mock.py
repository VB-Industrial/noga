"""Deterministic kinematic test double, NOT a biomechanical or motor simulation."""

import time
from dataclasses import replace

from ..interfaces import DeviceError
from ..state import MotorState, Reading


class MockMotor:
    def __init__(self, *, clock=time.monotonic):
        self.clock = clock
        self.enabled = False
        self.connected = True
        self.freeze = False
        self.fail_stop = False
        self.fail_disable = False
        self.position = self.velocity = self.current = self.torque = 0.0
        self.target = 0.0
        self.mode = "disabled"
        self.opened = False
        self._last = self.clock()
        self._cached = MotorState()

    def open(self):
        self.opened = True
        self.enabled = False
        self.mode = "disabled"
        self._last = self.clock()

    def read(self):
        if not self.opened or not self.connected:
            raise DeviceError("mock motor disconnected")
        if self.freeze:
            return self._cached
        now = self.clock()
        dt = max(0.0, now - self._last)
        self._last = now
        if self.enabled:
            if self.mode == "position":
                step = max(-0.2 * dt, min(0.2 * dt, self.target - self.position))
                self.velocity = step / dt if dt else 0.0
                self.position += step
            elif self.mode == "velocity":
                self.velocity = self.target
                self.position += self.velocity * dt
        else:
            self.velocity = self.current = self.torque = 0.0

        def sample(value):
            return Reading(value, now, True)

        self._cached = MotorState(
            position=sample(self.position),
            velocity=sample(self.velocity),
            current=sample(self.current),
            torque=sample(self.torque),
            temperature_mcu=sample(293.15),
            temperature_stator=sample(293.15),
            enabled=sample(self.enabled),
            mode=self.mode,
        )
        return self._cached

    def enable(self):
        if not self.connected:
            raise DeviceError("mock motor disconnected")
        self.enabled = True
        self.target = self.current = self.torque = self.velocity = 0.0
        self.mode = "neutral"

    def disable(self):
        if self.fail_disable:
            raise DeviceError("mock disable failed")
        self.enabled = False
        self.mode = "disabled"
        self.current = self.torque = self.velocity = 0.0

    def stop(self):
        if self.fail_stop:
            raise DeviceError("mock stop failed")
        self.disable()

    def _command(self, mode, value):
        if not self.enabled or not self.connected:
            raise DeviceError("mock motor is disabled or disconnected")
        self.mode, self.target = mode, value

    def set_position(self, value, *, streaming=False):
        self._command("position", value)

    def set_servo(self, *, angle, velocity=0.0, kp, kd, torque_ff=0.0):
        # Kinematic mock: records a position target, does not simulate PD forces.
        self._command("position", angle)

    def set_velocity(self, value):
        self._command("velocity", value)

    def set_torque(self, value):
        self._command("torque", value)
        self.torque = value

    def set_current(self, value):
        self._command("current", value)
        self.current = value

    def close(self):
        self.enabled = False
        self.opened = False
        self._cached = replace(self._cached, enabled=Reading())
