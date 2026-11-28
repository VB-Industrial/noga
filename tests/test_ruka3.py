import asyncio
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest

from leg.actuators.ruka3 import RUKA3Motor, RUKA3Session
from leg.interfaces import DeviceError
from leg.state import Reading


def test_ruka3_heartbeat_queue_size_is_not_a_fault():
    session = RUKA3Session("can0", 42, 109)
    session.heartbeat = Reading({"health": 0, "status": 3}, time.monotonic(), True)
    assert not session.snapshot().errors
    session.heartbeat = Reading({"health": 2, "status": 0}, time.monotonic(), True)
    assert session.snapshot().errors
    session.heartbeat = Reading({"health": 0, "status": 0}, 0, True)
    assert session.snapshot().errors


def test_no_arm_write_without_saved_mechanical_calibration():
    class Session:
        writes = []

        async def read_register(self, name):
            return {"calib_valid": True, "limits": [0] * 9}[name]

        async def _access(self, *args):
            self.writes.append(args)

    motor = RUKA3Motor()
    motor.session = Session()
    motor._verified = True
    with pytest.raises(DeviceError, match="man_cal"):
        asyncio.run(motor._enable())
    assert motor.session.writes == []


def test_background_watchdog_disables_without_leg_update():
    async def run():
        motor = RUKA3Motor()
        disabled = asyncio.Event()
        session = motor.session

        async def disable():
            session.motor = replace(session.motor, enabled=Reading(False, time.monotonic(), True))
            disabled.set()

        async def poll():
            pass

        session.disable = disable
        session.poll = poll
        motor._motion_enabled = True
        motor._command_at = time.monotonic() - 0.3
        task = asyncio.create_task(motor._poll())
        try:
            await asyncio.wait_for(disabled.wait(), 0.2)
            assert not motor._motion_enabled
            assert motor.read().enabled.value is False
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(run())


def test_position_write_disarms_stream_watchdog_and_current_rearms_it():
    async def run():
        motor = RUKA3Motor()
        motor._motion_enabled = True
        writes = []

        async def access(name, value):
            writes.append((name, value))

        motor.session._access = access
        await motor._set("set_pos", 0.1, streaming=False)
        assert writes == [("set_pos", 0.1)]
        assert not motor._streaming_command
        await motor._set("set_current", 0)
        assert motor._streaming_command
        await motor._set("set_pos", -0.1, streaming=True)
        assert motor._streaming_command  # move retains the watchdog

    asyncio.run(run())


def test_real_dsdl_register_arrays_pwm_verification_and_source_filter():
    pytest.importorskip("pycyphal")
    pytest.importorskip("uavcan.register")
    pytest.importorskip("voltbro.foc")

    async def run():
        import pycyphal.dsdl
        import pycyphal.transport.loopback
        import uavcan.primitive.array as arrays
        import uavcan.register as registers
        import voltbro.foc

        session = RUKA3Session("loopback", 42, 43,
                              transport=pycyphal.transport.loopback.LoopbackTransport(42))
        await session.open()
        session.node_id = 42
        diag = [1, 0, 1, 1, 0, 0, 0, 1 << 15, 0, 0, 0]
        writes = []
        allow_disable = False

        async def access(request, metadata):
            name = bytes(request.name.name).decode()
            if request.value.integer32 is not None:
                value = int(request.value.integer32.value[0])
                writes.append((name, value))
                if allow_disable:
                    diag[1] = 0
                    diag[7] = 0
            elif request.value.real32 is not None:
                writes.append((name, float(request.value.real32.value[0])))
            if name == "arm":
                value = registers.Value_1_0(
                    integer32=arrays.Integer32_1_0(value=[diag[1], 0, 0, 0, 0]))
            elif name == "tmc_diag":
                value = registers.Value_1_0(integer32=arrays.Integer32_1_0(value=diag))
            elif name == "set_current":
                value = registers.Value_1_0(real32=arrays.Real32_1_0(value=[0.1]))
            else:
                value = registers.Value_1_0()
            return registers.Access_1_0.Response(value=value)

        session.presentation.get_server_with_fixed_service_id(
            registers.Access_1_0).serve_in_background(access)
        try:
            subscriber = session.presentation.make_subscriber(voltbro.foc.command_1_0, 1126)
            await session.set_servo(0.2, -0.1, 1.5, 0.3, 0.0)
            received = await subscriber.receive_for(1.0)
            assert received is not None
            command = received[0]
            assert command.angle.radian == pytest.approx(0.2)
            assert command.velocity.radian_per_second == pytest.approx(-0.1)
            assert command.angle_kp.value == pytest.approx(1.5)
            assert command.velocity_kp.value == pytest.approx(0.3)
            assert command._torque.newton_meter == 0
            # A zero logical flag does not prove hardware PWM is disabled.
            with pytest.raises(DeviceError, match="PWM disable"):
                await session.disable()
            assert session.motor.enabled.value is True
            assert session.last_poll_error
            allow_disable = True
            await session.disable()
            assert session.motor.enabled.value is False
            assert session.last_poll_error is None
            await session._access("set_current", 0.1)
            assert writes[-1][0] == "set_current"
            assert writes[-1][1] == pytest.approx(0.1)
            with pytest.raises(DeviceError, match="rejected"):
                await session.read_register("unknown")
            message = pycyphal.dsdl.update_from_builtin(voltbro.foc.state_simple_1_0(), {
                "timestamp": {"microsecond": 123}, "angle": {"radian": 0.2},
                "velocity": {"radian_per_second": 0.3}, "current": {"ampere": 0.1},
                "mcu_temp": {"kelvin": 300}, "stator_temp": {"kelvin": 301},
            })
            transfer = SimpleNamespace(source_node_id=99,
                                       timestamp=SimpleNamespace(monotonic=1.0))
            session._on_state(message, transfer)
            assert session.motor.position.value is None
            transfer.source_node_id = 42
            session._on_state(message, transfer)
            assert session.motor.position.value == pytest.approx(0.2)
            assert session.motor.position.timestamp == 1.0
            assert session.motor.current.value == pytest.approx(0.1)
            assert session.motor.torque.value is None
        finally:
            session.close()

    asyncio.run(run())


@pytest.mark.parametrize("disable_fails", [False, True])
def test_motor_close_attempts_disable_before_closing_transport(monkeypatch, disable_fails):
    from leg.actuators.vbdrive import VBDriveReadOnly

    events = []
    motor = RUKA3Motor()
    motor._verified = True
    motor._loop = SimpleNamespace(is_running=lambda: True)

    def disable():
        events.append("disable")
        if disable_fails:
            raise DeviceError("No disable acknowledgement")

    monkeypatch.setattr(motor, "disable", disable)
    monkeypatch.setattr(VBDriveReadOnly, "close", lambda self: events.append("close"))
    if disable_fails:
        with pytest.raises(DeviceError, match="acknowledgement"):
            motor.close()
    else:
        motor.close()
    assert events == ["disable", "close"]
    assert motor._verified is False


@pytest.mark.parametrize("value,accepted", [(2.0, True), (-2.0, True), (2.01, False)])
def test_bench_current_command_boundary(value, accepted):
    motor = RUKA3Motor()
    motor._motion_enabled = True
    writes = []

    async def access(name, number):
        writes.append((name, number))

    motor.session._access = access
    if accepted:
        asyncio.run(motor._set("set_current", value))
        assert writes == [("set_current", value)]
    else:
        with pytest.raises(ValueError, match="2 A"):
            asyncio.run(motor._set("set_current", value))
        assert not writes
