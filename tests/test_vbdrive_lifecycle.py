"""Check bounded thread/lifecycle and disable-only semantics without any hardware transport."""

import asyncio
import time

import pytest

from leg.actuators import vbdrive
from leg.interfaces import DeviceError
from leg.service import BusLock
from leg.state import MotorState, Reading


class FakeSession:
    revision = "5.0.0"
    events = []

    def __init__(self, *args, **kwargs):
        self.events = []
        self.motor = MotorState()
        self.poll_count = 0

    async def open(self):
        self.events.append("open")

    async def identify(self):
        self.events.append("identify")

    async def read_register(self, name):
        self.events.append(name)
        return self.revision if name == "firmware_rev" else "M4310"

    async def disable(self):
        self.events.append("disable")

    async def poll(self):
        self.poll_count += 1
        await asyncio.sleep(0.001)

    def snapshot(self):
        return MotorState(enabled=Reading(False, time.monotonic(), True))

    def close(self):
        self.events.append("close")


def test_bridge_lifecycle_disable_only_and_lock(monkeypatch):
    monkeypatch.setattr(vbdrive, "VBDriveSession", FakeSession)
    motor = vbdrive.VBDriveReadOnly("TEST-NO-CAN", 42, 43, "5.0.0")
    try:
        motor.open()
        assert motor.session.events[:5] == [
            "open",
            "identify",
            "firmware_rev",
            "vbdrive_model",
            "disable",
        ]
        with pytest.raises(RuntimeError):
            with BusLock("TEST-NO-CAN"):
                pass
        motor.disable()
        assert motor.session.events.count("disable") == 2
    finally:
        motor.close()
    assert not motor._thread.is_alive()
    assert motor.session.events[-1] == "close"
    with BusLock("TEST-NO-CAN"):
        pass
    # Reopening must clear the ready signal and create a fresh loop.
    motor.open()
    motor.close()
    assert not motor._thread.is_alive()


def test_mismatch_closes_without_register_writes(monkeypatch):
    class Wrong(FakeSession):
        revision = "0000000000000000"

    monkeypatch.setattr(vbdrive, "VBDriveSession", Wrong)
    motor = vbdrive.VBDriveReadOnly("TEST-WRONG-NO-CAN", 42, 43, "5.0.0")
    with pytest.raises(DeviceError, match="mismatch"):
        motor.open()
    assert "disable" not in motor.session.events
    assert not motor._thread.is_alive()
    with BusLock("TEST-WRONG-NO-CAN"):
        pass


@pytest.mark.parametrize("revision", ["6.0.0", "a7cff73ed7a824d1", "", None])
def test_unreviewed_revision_rejected_before_opening_can(revision):
    with pytest.raises(ValueError, match="expected VBDrive 5.0.0"):
        vbdrive.VBDriveReadOnly("TEST-NO-CAN", 42, 43, revision)
