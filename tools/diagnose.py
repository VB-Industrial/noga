#!/usr/bin/env python3
"""Passive telemetry/register diagnostics: no enables, register writes or motion."""

import argparse
import asyncio
import json
from dataclasses import asdict

from leg.cyphal import VBDriveSession
from leg.service import BusLock


async def diagnose(args):
    session = VBDriveSession(args.channel, args.local_node_id, args.node_id)
    try:
        await session.open()
        identity = await session.identify()
        for register in (
            "firmware_rev",
            "vbdrive_model",
            "gear",
            "ang_enc",
            "ang_dir",
            "ang_off",
            "min_ang",
            "max_ang",
            "max_i",
            "max_spd",
            "max_tq",
            "kt",
            "is_on",
            "cmd_errors",
            "is_fault",
        ):
            try:
                await session.read_register(register)
            except Exception as exc:
                session.registers[register] = {"error": str(exc)}
        await session.poll()
        await asyncio.sleep(1.1)  # allow the 1 Hz heartbeat; outside any control loop
        print(
            json.dumps(
                {
                    "identity": identity,
                    "registers": session.registers,
                    "motor": asdict(session.snapshot()),
                    "heartbeat": asdict(session.heartbeat),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    finally:
        session.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", required=True)
    parser.add_argument("--local-node-id", type=int, required=True)
    parser.add_argument("--node-id", type=int, required=True)
    args = parser.parse_args()
    with BusLock(args.channel):
        asyncio.run(diagnose(args))
