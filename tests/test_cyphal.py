"""Real generated DSDL and PyCyphal serialization, using only an in-process transport."""

import asyncio
import math
import time

import pytest

pytest.importorskip("pycyphal")
pytest.importorskip("uavcan.node")
pytest.importorskip("voltbro.foc")

from leg.cyphal import VBDriveSession  # noqa: E402
from leg.interfaces import DeviceError, UnsupportedOperation  # noqa: E402


def test_real_dsdl_telemetry_services_and_source_filtering():
    async def run():
        import pycyphal.dsdl
        import pycyphal.presentation
        import pycyphal.transport.loopback
        import uavcan.node
        import uavcan.primitive.array
        import uavcan.register
        import voltbro.foc

        # Loopback returns messages with the local node as source. No SocketCAN is opened.
        session = VBDriveSession(
            "not-a-can-device", 42, 43, transport=pycyphal.transport.loopback.LoopbackTransport(42)
        )
        await session.open()
        session.node_id = 42  # synthetic peer is the same in-process loopback node
        register = uavcan.register
        values = {
            "is_on": False,
            "firmware_rev": "5.0.0",
            "bus_current": 0.125,
            "temp_mcu": 300.0,
            "temp_stator": 301.0,
        }
        writes = []

        async def access(request, metadata):
            name = bytes(request.name.name).decode()
            if request.value.bit is not None:
                writes.append((name, bool(request.value.bit.value[0])))
                values[name] = bool(request.value.bit.value[0])
            value = values.get(name)
            if isinstance(value, bool):
                arm = register.Value_1_0(bit=uavcan.primitive.array.Bit_1_0(value=[value]))
            elif isinstance(value, str):
                arm = register.Value_1_0(string=uavcan.primitive.String_1_0(value=value))
            elif isinstance(value, float):
                arm = register.Value_1_0(real32=uavcan.primitive.array.Real32_1_0(value=[value]))
            else:
                arm = register.Value_1_0()
            return register.Access_1_0.Response(value=arm)

        async def info(request, metadata):
            return uavcan.node.GetInfo_1_0.Response(name="org.voltbro.vbdrive")

        session.presentation.get_server_with_fixed_service_id(
            register.Access_1_0
        ).serve_in_background(access)
        session.presentation.get_server_with_fixed_service_id(
            uavcan.node.GetInfo_1_0
        ).serve_in_background(info)
        pub = session.presentation.make_publisher(voltbro.foc.State_1_0, 3811)
        beat = session.presentation.make_publisher(uavcan.node.Heartbeat_1_0, 7509)
        try:
            assert await session.identify()
            assert await session.read_register("firmware_rev") == "5.0.0"
            await pub.publish(
                pycyphal.dsdl.update_from_builtin(
                    voltbro.foc.State_1_0(),
                    {
                        "timestamp": {"microsecond": 123000},
                        "pos": {"radian": 0.2},
                        "vel": {"radian_per_second": 0.1},
                        "torq": {"newton_meter": 0.3},
                    },
                )
            )
            await beat.publish(uavcan.node.Heartbeat_1_0())
            await asyncio.sleep(0.02)
            await session.poll()
            state = session.snapshot()
            assert state.position.value == pytest.approx(0.2)
            assert state.velocity.value == pytest.approx(0.1)
            assert state.torque.value == pytest.approx(0.3)
            assert state.current.value == 0.125
            assert state.temperature_mcu.value == 300.0
            assert state.mode is None
            assert not state.errors
            assert state.position.source_timestamp == pytest.approx(0.123)
            assert abs(state.position.timestamp - time.monotonic()) < 1
            old_stamp = state.position.timestamp
            session.node_id = 43
            await pub.publish(
                pycyphal.dsdl.update_from_builtin(voltbro.foc.State_1_0(), {"pos": {"radian": 9.0}})
            )
            await asyncio.sleep(0.02)
            assert session.motor.position.timestamp == old_stamp
            session.node_id = 42
            await session.disable()
            assert writes == [("is_on", False)]
            with pytest.raises(DeviceError, match="unavailable"):
                await session.read_register("nonexistent")
            values["bus_current"] = math.nan
            await session.poll()
            assert not session.motor.current.valid
        finally:
            session.close()

    asyncio.run(run())


def test_hardware_enable_is_explicitly_unavailable_without_opening_can():
    from leg.actuators.vbdrive import VBDriveReadOnly

    motor = VBDriveReadOnly("no-bus", 42, 43, "5.0.0")
    with pytest.raises(UnsupportedOperation):
        motor.enable()
    with pytest.raises(UnsupportedOperation):
        motor.set_current(1.0)
    with pytest.raises(DeviceError, match="Identity"):
        motor.disable()
