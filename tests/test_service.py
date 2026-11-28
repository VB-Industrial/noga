import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

from leg.service import BusLock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("vbboot_tool", ROOT / "tools/vbboot.py")
vbboot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vbboot)


def test_bus_ownership_is_exclusive_and_released():
    with BusLock("noga-test-only"):
        with pytest.raises(RuntimeError, match="already owned"):
            with BusLock("noga-test-only"):
                pass
        with BusLock("noga-other-test-only"):
            pass
    with BusLock("noga-test-only"):
        pass


def record(address, kind, data):
    raw = bytes([len(data), address >> 8, address & 255, kind]) + data
    return ":" + (raw + bytes([-sum(raw) & 255])).hex().upper()


def test_updater_preview_checks_pinned_uploader_and_rejects_full_image(tmp_path, monkeypatch):
    uploader = ROOT / ".upstream/VBBoot/tools/flash_bootloader_socketcan.py"
    if not uploader.exists():
        pytest.skip("Run tools/prepare_upstream.py for VBBoot source validation")
    image = tmp_path / "app.hex"
    # Valid G431 vector-table prefix and application-only Intel HEX, never sent anywhere.
    image.write_text(
        "\n".join(
            [
                record(0, 4, b"\x08\x00"),
                record(0x3000, 0, bytes.fromhex("0080002001310008")),
                record(0, 1, b""),
            ]
        )
        + "\n"
    )
    args = SimpleNamespace(
        upstream=ROOT / ".upstream",
        hex=image,
        app_end=0x08020000,
        channel="NOT_REAL",
        boot_can_id=0x444,
        id_format="standard",
        brs=True,
        execute=False,
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("Preview attempted to launch a process")

    monkeypatch.setattr(vbboot.subprocess, "run", forbidden)
    plan = vbboot.prepare(args)
    assert plan["execute"] is False
    assert "--ack-each-frame" in plan["command"]
    assert plan["firmware_sha256"]
    image.write_text(
        "\n".join(
            [
                record(0, 4, b"\x08\x00"),
                record(0, 0, b"\x01\x02"),
                record(0x3000, 0, b"\x01\x02"),
                record(0, 1, b""),
            ]
        )
        + "\n"
    )
    with pytest.raises(ValueError, match="application-only"):
        vbboot.prepare(args)


def test_updater_requires_physical_unloading_before_execute():
    with pytest.raises(SystemExit) as error:
        vbboot.main(
            [
                "--hex",
                "never.hex",
                "--channel",
                "NOT_REAL",
                "--local-node-id",
                "42",
                "--node-id",
                "43",
                "--boot-can-id",
                "0x444",
                "--id-format",
                "standard",
                "--app-end",
                "0x08020000",
                "--firmware-before",
                "before",
                "--firmware-after",
                "after",
                "--execute",
            ]
        )
    assert error.value.code == 2


def test_updater_transaction_with_fake_target_and_fake_uploader(monkeypatch, capsys):
    import asyncio
    from subprocess import CompletedProcess

    events = []

    class Session:
        revision = "before"
        opens = 0

        def __init__(self, *args, **kwargs):
            pass

        async def open(self):
            self.opens += 1
            events.append("open")

        async def identify(self):
            events.append("identity")
            return {"unique_id": [1, 2, 3]}

        async def read_register(self, name):
            events.append(name)
            if name == "device":
                return "vbdrive"
            return "before" if self.opens == 1 else "after"

        async def disable(self):
            events.append("disable")

        async def request_bootloader(self):
            events.append("boot")
            raise vbboot.CommunicationTimeout("Reboot before response")

        def close(self):
            events.append("close")

    def uploader(*args, **kwargs):
        assert events[-1] == "close"
        events.append("upload")
        return CompletedProcess(args, 0, stdout="flash_complete\n", stderr="")

    monkeypatch.setattr(vbboot, "VBDriveSession", Session)
    monkeypatch.setattr(vbboot.subprocess, "run", uploader)
    args = SimpleNamespace(
        channel="TEST-NO-CAN",
        local_node_id=42,
        node_id=43,
        firmware_before="before",
        firmware_after="after",
    )
    asyncio.run(vbboot.execute(args, {"command": ["FAKE-UPLOADER"]}))
    assert events == [
        "open",
        "identity",
        "firmware_rev",
        "device",
        "disable",
        "boot",
        "close",
        "upload",
        "open",
        "identity",
        "disable",
        "firmware_rev",
        "close",
    ]
    assert "verified" in capsys.readouterr().out


def test_updater_firmware_mismatch_never_enters_boot(monkeypatch):
    import asyncio

    class Session:
        def __init__(self, *args, **kwargs):
            pass

        async def open(self):
            pass

        async def identify(self):
            return {"unique_id": [1]}

        async def read_register(self, name):
            return "wrong"

        async def request_bootloader(self):
            raise AssertionError("Must not enter boot")

        def close(self):
            pass

    monkeypatch.setattr(vbboot, "VBDriveSession", Session)
    args = SimpleNamespace(
        channel="TEST-NO-CAN", local_node_id=42, node_id=43, firmware_before="expected"
    )
    with pytest.raises(vbboot.DeviceError, match="Firmware mismatch"):
        asyncio.run(vbboot.execute(args, {}))


def test_updater_does_not_mistake_unavailable_pwm_for_confirmed_off(monkeypatch):
    import asyncio
    import time

    from leg.state import Reading

    class Session:
        heartbeat = Reading({"mode": 2}, time.monotonic(), True)

        async def disable(self):
            raise vbboot.DeviceError("Register unavailable: is_on")

    async def no_sleep(delay):
        pass

    monkeypatch.setattr(vbboot.asyncio, "sleep", no_sleep)
    with pytest.raises(vbboot.DeviceError, match="unavailable"):
        asyncio.run(vbboot.confirm_disabled(Session()))
    assert asyncio.run(vbboot.confirm_disabled(Session(), True)) is None
    Session.heartbeat = Reading({"mode": 0}, time.monotonic(), True)
    with pytest.raises(vbboot.DeviceError, match="MAINTENANCE"):
        asyncio.run(vbboot.confirm_disabled(Session(), True))
    Session.heartbeat = Reading({"mode": 2}, time.monotonic() - 10, True)
    with pytest.raises(vbboot.DeviceError, match="MAINTENANCE"):
        asyncio.run(vbboot.confirm_disabled(Session(), True))
