"""Small bench adapter for the commissioned RUKA3 G431 register contract.

No calibration, automatic enabling, or firmware updates. Current is reported Iq;
the drive may retain its last Iq while disabled. Torque is intentionally omitted
because the current G431 Kt scale is not a measured Nm calibration.
"""

import asyncio
import math
import time
from dataclasses import replace

from ..cyphal import VBDriveSession
from ..interfaces import CommunicationTimeout, DeviceError, UnsupportedOperation
from ..state import Reading
from .vbdrive import VBDriveReadOnly


class RUKA3Session(VBDriveSession):
    # RUKA3 publishes TX queue size here, not the VBDrive interlock bitmask.
    vendor_status_is_fault = False
    state_type = "state_simple_1_0"
    state_subject = 1001

    async def set_servo(self, angle, velocity, kp, kd, torque_ff):
        import pycyphal.dsdl

        if not hasattr(self, "_servo_publisher"):
            self._servo_publisher = self.presentation.make_publisher(
                self.foc_types.command_1_0, 1126)
        message = pycyphal.dsdl.update_from_builtin(self.foc_types.command_1_0(), {
            "angle": {"radian": angle},
            "velocity": {"radian_per_second": velocity},
            "angle_kp": {"value": kp}, "velocity_kp": {"value": kd},
            "torque": {"newton_meter": torque_ff},
        })
        if not await self._servo_publisher.publish(message):
            raise CommunicationTimeout("RUKA3 servo publication timed out")

    def _on_state(self, message, transfer):
        if transfer.source_node_id != self.node_id:
            return
        stamp = float(transfer.timestamp.monotonic)
        source = float(message.timestamp.microsecond) * 1e-6

        def sample(value):
            value = float(value)
            return Reading(value, stamp, math.isfinite(value), source)

        self.motor = replace(
            self.motor,
            position=sample(message.angle.radian),
            velocity=sample(message.velocity.radian_per_second),
            current=sample(message.current.ampere),
            temperature_mcu=sample(message.mcu_temp.kelvin),
            temperature_stator=sample(message.stator_temp.kelvin),
        )
        self._reported_fault = bool(message.has_fault.value)

    async def _access(self, name, value=None, kind="real32"):
        r = self.register_types
        request = r.Access_1_0.Request(name=r.Name_1_0(name=name))
        if value is not None:
            dtype = {"real32": self.array_types.Real32_1_0,
                     "integer32": self.array_types.Integer32_1_0}[kind]
            request.value = r.Value_1_0(**{kind: dtype(value=[value])})
        result = await self._client(r.Access_1_0).call(request)
        if result is None:
            raise CommunicationTimeout(f"No RUKA3 register response: {name}")
        response, transfer = result
        union = response.value
        if union.empty is not None:
            raise DeviceError(f"RUKA3 register unavailable or command rejected: {name}")
        if union.string is not None:
            data = bytes(union.string.value).decode("utf-8")
        else:
            for arm_name in ("bit", "real32", "natural32", "integer32"):
                arm = getattr(union, arm_name)
                if arm is not None:
                    values = arm.value.tolist()
                    data = values[0] if len(values) == 1 else values
                    break
            else:
                raise DeviceError(f"Unsupported RUKA3 register: {name}")
        self.registers[name] = data
        self.register_samples[name] = Reading(data, float(transfer.timestamp.monotonic), True)
        return data

    async def poll(self):
        try:
            diag = await self.read_register("tmc_diag")
            stamp = self.register_samples["tmc_diag"].timestamp
            logical, pwm = bool(diag[1]), bool(diag[7] & (1 << 15))
            self.motor = replace(self.motor, enabled=Reading(logical or pwm, stamp, True))
            if logical != pwm:
                raise DeviceError("RUKA3 logical enable disagrees with hardware PWM")
            self.last_poll_error = None
        except Exception as exc:
            self.last_poll_error = str(exc)
        return self.snapshot()

    def snapshot(self):
        state = super().snapshot()
        if getattr(self, "_reported_fault", False):
            state = replace(state, errors=(*state.errors, "RUKA3 reports a drive fault"))
        return state

    async def disable(self):
        await self._access("arm", 0, "integer32")
        await self.poll()
        if self.last_poll_error or self.motor.enabled.value is not False:
            raise DeviceError("RUKA3 hardware PWM disable not confirmed")


class RUKA3Motor(VBDriveReadOnly):
    def __init__(self, channel="can0", local_node_id=42, node_id=109, *,
                 expected_firmware_rev="f8ccb2a64cd78146", timeout_s=0.2):
        super().__init__(channel, local_node_id, node_id, "5.0.0", timeout_s=timeout_s)
        self.session = RUKA3Session(channel, local_node_id, node_id, timeout_s=timeout_s)
        self.expected_firmware_rev = expected_firmware_rev
        self._latest = self.session.motor
        self._command_at = None
        self._motion_enabled = False
        self._streaming_command = True

    async def _open(self):
        await self.session.open()
        await self.session.identify()
        rev = await self.session.read_register("fw_rev")
        if rev != self.expected_firmware_rev:
            raise DeviceError(f"RUKA3 firmware mismatch: {rev}")
        if await self.session.read_register("model") != "M4310":
            raise DeviceError("Expected G431 M4310 register profile")
        self._verified = True
        await self.session.disable()
        self._poll_task = asyncio.create_task(self._poll())
        deadline = time.monotonic() + 3
        while not (self.session.motor.position.fresh(time.monotonic(), 0.1)
                   and self.session.heartbeat.fresh(time.monotonic(), 2.5)):
            if time.monotonic() > deadline:
                raise DeviceError("RUKA3 telemetry/heartbeat did not arrive")
            await asyncio.sleep(0.01)
        self._latest = self.session.snapshot()

    async def _poll(self):
        while True:
            # Run independently of the user's Leg.update()/research loop.
            if self._motion_enabled and self._streaming_command and time.monotonic() - self._command_at > 0.25:
                try:
                    await self.session.disable()
                    self._motion_enabled = False
                except Exception as exc:
                    self.session.last_poll_error = f"RUKA3 watchdog disable failed: {exc}"
                    self._latest = self.session.snapshot()
                    await asyncio.sleep(0.02)
                    continue
            await self.session.poll()
            self._latest = self.session.snapshot()
            await asyncio.sleep(0.02)

    def read(self):
        # Telemetry callbacks replace immutable snapshots at the publication rate;
        # register polling must not throttle the data returned to the user loop.
        return self.session.snapshot()

    async def _enable(self):
        if not self._verified:
            raise DeviceError("RUKA3 identity not verified")
        if not await self.session.read_register("calib_valid"):
            raise DeviceError("RUKA3 electrical calibration unavailable")
        limits = await self.session.read_register("limits")
        if not limits[0]:
            raise DeviceError("RUKA3 man_cal has not been completed and saved")
        await self.session._access("arm", 1, "integer32")
        await self.session.poll()
        if self.session.last_poll_error or self.session.motor.enabled.value is not True:
            raise DeviceError("RUKA3 enable not confirmed")
        self._command_at = time.monotonic()
        self._streaming_command = True
        self._motion_enabled = True
        self._latest = self.session.snapshot()

    def enable(self):
        self._call(self._enable())

    async def _disable(self):
        await self.session.disable()
        self._motion_enabled = False
        self._latest = self.session.snapshot()

    def disable(self):
        if not self._verified:
            raise DeviceError("Identity not verified; refusing register writes")
        self._call(self._disable())

    async def _set(self, name, value, *, streaming=True):
        if not self._motion_enabled:
            raise DeviceError("RUKA3 requires explicit enable")
        if isinstance(value, bool) or not math.isfinite(value):
            raise ValueError("Command must be finite")
        if name == "set_current" and abs(value) > 2.0:
            raise ValueError("RUKA3 bench current limit is 2 A")
        await self.session._access(name, float(value))
        self._command_at = time.monotonic()
        self._streaming_command = streaming

    def set_current(self, value):
        self._call(self._set("set_current", value))

    def set_position(self, value, *, streaming=False):
        self._call(self._set("set_pos", value, streaming=streaming))

    async def _set_servo(self, angle, velocity, kp, kd, torque_ff):
        if not self._motion_enabled:
            raise DeviceError("RUKA3 requires explicit enable")
        if any(isinstance(v, bool) or not math.isfinite(v)
               for v in (angle, velocity, kp, kd, torque_ff)) or kp < 0 or kd < 0:
            raise ValueError("Servo values must be finite; gains must be nonnegative")
        if torque_ff != 0:
            raise UnsupportedOperation("Physical torque scale has not been calibrated")
        await self.session.set_servo(angle, velocity, kp, kd, torque_ff)
        self._command_at = time.monotonic()
        self._streaming_command = True

    def set_servo(self, *, angle, velocity=0.0, kp, kd, torque_ff=0.0):
        self._call(self._set_servo(angle, velocity, kp, kd, torque_ff))

    def set_velocity(self, value):
        raise UnsupportedOperation("RUKA3 MVP supports current and position commands")

    def set_torque(self, value):
        raise UnsupportedOperation("Physical torque scale has not been calibrated")

    def close(self):
        try:
            if self._verified and self._loop and self._loop.is_running():
                self.disable()
        finally:
            try:
                super().close()
            finally:
                self._verified = False
