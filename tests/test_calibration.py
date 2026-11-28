import asyncio
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

from leg.cyphal import VBDriveSession
from leg.interfaces import CommunicationTimeout, DeviceError


def tool():
    spec = importlib.util.spec_from_file_location(
        "calibrate_tool", Path(__file__).resolve().parents[1] / "tools/calibrate.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_calibration_start_does_not_retry_ambiguous_timeout():
    session = VBDriveSession("unused", 27, 109)
    calls = []

    async def access(name, value):
        calls.append((name, value))
        raise CommunicationTimeout("lost acknowledgement")

    session._access = access
    with pytest.raises(CommunicationTimeout):
        asyncio.run(session.request_calibration())
    assert calls == [("calibrate", True)]


def test_calibration_request_checks_acceptance():
    session = VBDriveSession("unused", 27, 109)

    async def reject(name, value):
        return False

    session._access = reject
    with pytest.raises(DeviceError, match="rejected"):
        asyncio.run(session.request_calibration())


@pytest.mark.parametrize(
    "start,valid,expected", [(False, True, 0), (True, True, 0), (True, False, 1)]
)
def test_tool_inspects_without_motion_and_preserves_existing_calibration(
    monkeypatch, start, valid, expected
):
    module = tool()
    calls = []

    class Session:
        started = False

        async def open(self):
            pass

        async def identify(self):
            return {}

        async def read_register(self, name):
            if name == "calibration_valid":
                return self.started or valid
            return 3 if self.started else 0

        async def request_calibration(self):
            calls.append("start")
            self.started = True

        async def disable(self):
            calls.append("disable")

        def close(self):
            calls.append("close")

    async def no_sleep(delay):
        pass

    monkeypatch.setattr(module, "VBDriveSession", lambda *args, **kwargs: Session())
    monkeypatch.setattr(module.asyncio, "sleep", no_sleep)
    args = SimpleNamespace(
        channel="unused",
        local_node_id=27,
        node_id=109,
        start=start,
        replace_existing=False,
        timeout=1,
    )
    if start and valid:
        with pytest.raises(DeviceError, match="Stored calibration is valid"):
            asyncio.run(module.run(args))
    else:
        asyncio.run(module.run(args))
    assert calls.count("start") == expected
    assert ("disable" in calls) == bool(expected)
    assert calls[-1] == "close"
