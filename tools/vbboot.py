#!/usr/bin/env python3
"""Preview by default; execute the pinned VBBoot uploader in an exclusive service session."""

import argparse
import asyncio
import hashlib
import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path

from leg.cyphal import VBDriveSession
from leg.interfaces import CommunicationTimeout, DeviceError
from leg.service import BusLock

ROOT = Path(__file__).resolve().parents[1]


def prepare(args):
    manifest = json.loads((ROOT / "docs/upstream.lock.json").read_text())
    entry = next(d for d in manifest["dependencies"] if d["name"] == "VBBoot")
    uploader = args.upstream / "VBBoot/tools/flash_bootloader_socketcan.py"
    digest = hashlib.sha256(uploader.read_bytes()).hexdigest()
    if digest != entry["files"]["tools/flash_bootloader_socketcan.py"]:
        raise ValueError("Uploader differs from the reviewed pinned VBBoot version")
    spec = importlib.util.spec_from_file_location("upstream_vbboot", uploader)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # Upstream loader extracts application addresses silently. Reject full/boot images here.
    base = 0
    for line in args.hex.read_text(encoding="ascii").splitlines():
        if not line.strip():
            continue
        record = bytes.fromhex(line.strip().removeprefix(":"))
        count, kind = record[0], record[3]
        if kind == 4:
            base = int.from_bytes(record[4:6], "big") << 16
        elif kind == 2:
            base = int.from_bytes(record[4:6], "big") << 4
        elif kind == 0 and count:
            start = base + int.from_bytes(record[1:3], "big")
            if not module.APP_START_ADDR <= start < start + count <= args.app_end:
                raise ValueError(
                    "Only application-only HEX within explicit flash bounds is allowed"
                )
    image = module.load_intel_hex(args.hex, app_end_addr=args.app_end)
    command = [
        sys.executable,
        str(uploader),
        "--hex",
        str(args.hex),
        "--channel",
        args.channel,
        "--node-id",
        hex(args.boot_can_id),
        "--id-format",
        args.id_format,
        "--app-end",
        hex(args.app_end),
        "--ack-each-frame",
    ]
    if args.brs:
        command.append("--brs")
    return {
        "command": command,
        "firmware_sha256": hashlib.sha256(args.hex.read_bytes()).hexdigest(),
        "application_bytes_before_padding": len(image),
        "uploader_sha256": digest,
        "execute": args.execute,
    }


async def confirm_disabled(session, allow_uninitialized=False):
    try:
        await session.disable()
        return True
    except DeviceError as exc:
        if not allow_uninitialized or str(exc) != "Register unavailable: is_on":
            raise
    # In this reviewed firmware, is_on is unavailable only when get_motor()==nullptr.
    # Keep this exception explicit, and never turn it into a PWM-OFF claim.
    await asyncio.sleep(1.1)
    heartbeat = session.heartbeat
    if not heartbeat.fresh(time.monotonic(), 2.5) or heartbeat.value["mode"] != 2:
        raise DeviceError("Uninitialized-drive update requires a fresh MAINTENANCE heartbeat")
    return None


async def execute(args, plan):
    session = VBDriveSession(args.channel, args.local_node_id, args.node_id, timeout_s=2)
    try:
        await session.open()
        identity = await session.identify()
        revision = await session.read_register("firmware_rev")
        if revision != args.firmware_before:
            raise DeviceError(f"Firmware mismatch: expected {args.firmware_before}, got {revision}")
        if await session.read_register("device") != "vbdrive":
            raise DeviceError("Target is not a VBDrive")
        allow_uninitialized = getattr(args, "allow_uninitialized", False)
        before_disabled = await confirm_disabled(session, allow_uninitialized)
        try:
            await session.request_bootloader()
        except CommunicationTimeout:
            pass  # Boot may reset before the register response is transmitted.
        session.close()
        try:
            result = await asyncio.to_thread(
                subprocess.run,
                plan["command"],
                check=True,
                capture_output=True,
                text=True,
                timeout=120,
            )
        except subprocess.CalledProcessError as exc:
            print(
                json.dumps(
                    {"result": "uploader_failed", "stdout": exc.stdout, "stderr": exc.stderr}
                ),
                flush=True,
            )
            raise
        if "flash_complete" not in result.stdout:
            raise DeviceError("Upstream uploader did not report flash_complete")
        await session.open()
        deadline = time.monotonic() + 10
        while True:
            try:
                after = await session.identify()
                break
            except CommunicationTimeout:
                if time.monotonic() >= deadline:
                    raise DeviceError("Application did not return after flashing") from None
                await asyncio.sleep(0.1)
        if after["unique_id"] != identity["unique_id"]:
            raise DeviceError("Device identity changed after flashing")
        # Application may auto-enable at startup: isolate hardware beforehand.
        after_disabled = await confirm_disabled(session, allow_uninitialized)
        revision = await session.read_register("firmware_rev")
        if revision != args.firmware_after:
            raise DeviceError(f"New firmware not verified: {revision}")
        expected_registers = {}
        for register in getattr(args, "expect_register", []):
            expected_registers[register] = await session.read_register(register)
        print(
            json.dumps(
                {
                    **plan,
                    "result": "verified",
                    "firmware_rev": revision,
                    "drive_disabled_before": before_disabled,
                    "drive_disabled": after_disabled,
                    "expected_registers": expected_registers,
                    "uploader_output": result.stdout,
                },
                indent=2,
            )
        )
    finally:
        session.close()


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--upstream", type=Path, default=ROOT / ".upstream")
    p.add_argument("--hex", type=Path, required=True)
    p.add_argument("--channel", required=True)
    p.add_argument("--local-node-id", type=int, required=True)
    p.add_argument("--node-id", type=int, required=True, help="Cyphal application node ID")
    p.add_argument(
        "--boot-can-id",
        type=lambda s: int(s, 0),
        required=True,
        help="Raw bootloader CAN ID, NOT assumed equal to application node ID",
    )
    p.add_argument("--id-format", choices=["standard", "extended"], required=True)
    p.add_argument("--app-end", type=lambda s: int(s, 0), required=True)
    p.add_argument("--firmware-before", required=True)
    p.add_argument("--firmware-after", required=True)
    p.add_argument("--brs", action="store_true")
    p.add_argument("--execute", action="store_true")
    p.add_argument("--mechanically-unloaded", action="store_true")
    p.add_argument(
        "--allow-uninitialized",
        action="store_true",
        help="Permit unavailable is_on only with a fresh MAINTENANCE heartbeat",
    )
    p.add_argument(
        "--expect-register",
        action="append",
        default=[],
        help="Require this register after flashing (repeatable)",
    )
    args = p.parse_args(argv)
    if args.execute and not args.mechanically_unloaded:
        p.error("--execute requires --mechanically-unloaded after physically unloading the stand")
    if not 0 <= args.boot_can_id <= (0x7FF if args.id_format == "standard" else 0x1FFFFFFF):
        p.error("boot CAN ID is out of range")
    # Validate application IDs even for a preview, without opening a transport.
    VBDriveSession(args.channel, args.local_node_id, args.node_id)
    plan = prepare(args)
    print(json.dumps(plan, indent=2), flush=True)
    if args.execute:
        with BusLock(args.channel):
            asyncio.run(execute(args, plan))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
