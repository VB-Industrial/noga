#!/usr/bin/env python3
"""Inspect calibration by default; --start explicitly initiates motor motion."""

import argparse
import asyncio
import json
import math

from leg.cyphal import VBDriveSession
from leg.interfaces import CommunicationTimeout, DeviceError
from leg.service import BusLock


async def run(args):
    # First inspection loads an 8 KiB EEPROM table in the firmware.
    session = VBDriveSession(args.channel, args.local_node_id, args.node_id, timeout_s=2)
    try:
        await session.open()
        identity = await session.identify()
        valid = await session.read_register("calibration_valid")
        status = await session.read_register("calibration_status")
        print(
            json.dumps(
                {"identity": identity, "calibration_valid": valid, "calibration_status": status}
            ),
            flush=True,
        )
        if not args.start:
            return
        if valid and not args.replace_existing:
            raise DeviceError("Stored calibration is valid; --replace-existing is required")
        if status in (1, 2):
            raise DeviceError("Calibration already queued or running")
        # A timeout is ambiguous; deliberately never resend the start request.
        await session.request_calibration()
        deadline = asyncio.get_running_loop().time() + args.timeout
        await asyncio.sleep(0.3)
        while asyncio.get_running_loop().time() < deadline:
            try:
                status = await session.read_register("calibration_status")
            except CommunicationTimeout:
                await asyncio.sleep(0.5)
                continue
            if status in (3, 4, 5):
                await session.disable()
                valid = await session.read_register("calibration_valid")
                print(
                    json.dumps(
                        {
                            "calibration_status": status,
                            "calibration_valid": valid,
                            "disabled_confirmed": True,
                        }
                    ),
                    flush=True,
                )
                if status != 3 or not valid:
                    raise DeviceError("Calibration did not finish successfully")
                return
            if status == 0:
                raise DeviceError("Calibration status reset; completion is unknown")
            await asyncio.sleep(0.5)
        raise CommunicationTimeout("Calibration outcome unknown; do not retry automatically")
    finally:
        session.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", required=True)
    parser.add_argument("--local-node-id", required=True, type=int)
    parser.add_argument("--node-id", required=True, type=int)
    parser.add_argument("--start", action="store_true", help="Causes calibration motion")
    parser.add_argument("--replace-existing", action="store_true")
    parser.add_argument("--timeout", type=float, default=180)
    args = parser.parse_args()
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("timeout must be finite and positive")
    with BusLock(args.channel):
        asyncio.run(run(args))


if __name__ == "__main__":
    main()
