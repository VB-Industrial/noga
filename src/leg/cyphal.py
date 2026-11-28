"""Existing PyCyphal transport/presentation; NO custom frames or serialization.

Contract: VBDrive a7cff73..., cyphal-types 6d1b907...; see upstream.lock.json.
Maintenance requests (bootloader/calibration) require explicit calls.
"""

import importlib
import math
import time
from dataclasses import replace

from .interfaces import CommunicationTimeout, DeviceError
from .state import MotorState, Reading


class VBDriveSession:
    vendor_status_is_fault = True
    state_type = "State_1_0"
    state_subject = 3811

    def __init__(self, channel, local_node_id, node_id, *, transport=None, timeout_s=0.2):
        if (
            type(node_id) is not int
            or type(local_node_id) is not int
            or not 1 <= node_id <= 127
            or not 1 <= local_node_id <= 127
            or local_node_id == node_id
        ):
            raise ValueError("Provide distinct explicit Cyphal node IDs in 1..127")
        if not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ValueError("timeout_s must be positive")
        self.channel, self.node_id, self.local_node_id = channel, node_id, local_node_id
        self.timeout_s = timeout_s
        self._provided_transport = transport is not None
        self._transport = transport
        self.presentation = None
        self._clients = {}
        self.motor = MotorState()
        self.heartbeat = Reading()
        self.registers = {}
        self.register_samples = {}
        self.identity = None
        self.last_poll_error = None

    async def open(self):
        if self.presentation is not None:
            raise DeviceError("Session is already open")
        try:
            import pycyphal.presentation

            self.node_types = importlib.import_module("uavcan.node")
            self.register_types = importlib.import_module("uavcan.register")
            self.array_types = importlib.import_module("uavcan.primitive.array")
            self.foc_types = importlib.import_module("voltbro.foc")
        except ImportError as exc:
            raise DeviceError(
                "Install noga-leg[can] and generate pinned DSDL; see deployment.md"
            ) from exc
        if self._transport is None:
            from pycyphal.transport.can import CANTransport
            from pycyphal.transport.can.media.socketcan import SocketCANMedia

            self._transport = CANTransport(SocketCANMedia(self.channel, mtu=64), self.local_node_id)
        self.presentation = pycyphal.presentation.Presentation(self._transport)
        self.presentation.make_subscriber(
            getattr(self.foc_types, self.state_type), self.state_subject, queue_capacity=32
        ).receive_in_background(self._on_state)
        self.presentation.make_subscriber(
            self.node_types.Heartbeat_1_0, 7509, queue_capacity=8
        ).receive_in_background(self._on_heartbeat)
        return self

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
            position=sample(message.pos.radian),
            velocity=sample(message.vel.radian_per_second),
            torque=sample(message.torq.newton_meter),
        )

    def _on_heartbeat(self, message, transfer):
        if transfer.source_node_id == self.node_id:
            self.heartbeat = Reading(
                {
                    "health": int(message.health.value),
                    "mode": int(message.mode.value),
                    "status": int(message.vendor_specific_status_code),
                    "uptime": int(message.uptime),
                },
                float(transfer.timestamp.monotonic),
                True,
            )

    def _client(self, dtype):
        if dtype not in self._clients:
            client = self.presentation.make_client_with_fixed_service_id(dtype, self.node_id)
            client.response_timeout = self.timeout_s
            self._clients[dtype] = client
        return self._clients[dtype]

    async def identify(self):
        import pycyphal.dsdl

        result = await self._client(self.node_types.GetInfo_1_0).call(
            self.node_types.GetInfo_1_0.Request()
        )
        if result is None:
            raise CommunicationTimeout(f"No GetInfo response from node {self.node_id}")
        self.identity = pycyphal.dsdl.to_builtin(result[0])
        return self.identity

    async def _access(self, name, value=None):
        r = self.register_types
        request = r.Access_1_0.Request(name=r.Name_1_0(name=name))
        if value is not None:
            request.value = r.Value_1_0(bit=self.array_types.Bit_1_0(value=[value]))
        result = await self._client(r.Access_1_0).call(request)
        if result is None:
            raise CommunicationTimeout(f"No register response: {name}")
        response, transfer = result
        union = response.value
        if union.empty:
            raise DeviceError(f"Register unavailable: {name}")
        if union.string:
            data = bytes(union.string.value).decode("utf-8")
        else:
            data = None
            for kind in ("bit", "real32", "natural32", "integer32"):
                arm = getattr(union, kind)
                if arm is not None and len(arm.value) == 1:
                    data = arm.value[0].item()
                    break
            if data is None:
                raise DeviceError(f"Unsupported register value: {name}")
        self.registers[name] = data
        valid = not isinstance(data, float) or math.isfinite(data)
        self.register_samples[name] = Reading(data, float(transfer.timestamp.monotonic), valid)
        return data

    async def read_register(self, name):
        return await self._access(name)

    async def disable(self):
        result = await self._access("is_on", False)
        if result is not False or await self.read_register("is_on") is not False:
            raise DeviceError("VBDrive disable not confirmed")
        self.motor = replace(self.motor, enabled=self.register_samples["is_on"])

    async def request_bootloader(self):
        # Some applications reboot before the register response reaches the host.
        # Only a missing response is tolerated by the caller, never an explicit rejection.
        result = await self._access("bootloader", True)
        if result is not True:
            raise DeviceError("VBDrive rejected bootloader request")

    async def request_calibration(self):
        """Queue an explicit calibration; acknowledgement is not completion.

        The firmware temporarily suspends CAN while using its shared arena.
        Never automatically retry this request after a communication timeout.
        """
        result = await self._access("calibrate", True)
        if result is not True:
            raise DeviceError("VBDrive rejected calibration request")

    async def cancel_pending_calibration(self):
        """Cancel a queued request only; cannot interrupt calibration with CAN paused."""
        result = await self._access("calibrate", False)
        if result is not False:
            raise DeviceError("VBDrive did not cancel the pending request")

    async def poll(self):
        mapping = {
            "bus_current": "current",
            "temp_mcu": "temperature_mcu",
            "temp_stator": "temperature_stator",
            "is_on": "enabled",
        }
        errors = []
        for register, field in mapping.items():
            try:
                await self.read_register(register)
                self.motor = replace(self.motor, **{field: self.register_samples[register]})
            except Exception as exc:
                errors.append(str(exc))  # retained timestamp exposes age of the old value
        self.last_poll_error = "; ".join(errors) if errors else None
        return self.snapshot()

    def snapshot(self):
        errors = []
        if not self.heartbeat.fresh(time.monotonic(), 2.5):
            errors.append("heartbeat missing or stale")
        elif self.heartbeat.value["health"] >= 2 or (
            self.vendor_status_is_fault and self.heartbeat.value["status"] != 0
        ):
            errors.append("VBDrive heartbeat reports interlock/fault")
        if self.last_poll_error:
            errors.append(self.last_poll_error)
        return replace(self.motor, errors=tuple(errors))

    def close(self):
        if self.presentation:
            self.presentation.close()
            self.presentation = None
        self._clients.clear()
        if not self._provided_transport:
            self._transport = None
