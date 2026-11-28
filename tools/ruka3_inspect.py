#!/usr/bin/env python3
"""Read RUKA3 register snapshots without sending enable or motion commands."""
import argparse
import asyncio
import json
import math

from leg.cyphal import VBDriveSession
from leg.interfaces import CommunicationTimeout, DeviceError
from leg.service import BusLock


async def inspect(args):
    session = VBDriveSession(args.channel, args.local_node_id, args.node_id, timeout_s=2)
    try:
        await session.open()
        result = {"identity": await session.identify(), "registers": {}}
        r = session.register_types
        for name in args.registers:
            request = r.Access_1_0.Request(name=r.Name_1_0(name=name))
            response = await session._client(r.Access_1_0).call(request)
            if response is None:
                raise CommunicationTimeout(f"No register response: {name}")
            union = response[0].value
            if union.empty is not None:
                raise DeviceError(f"Register unavailable: {name}")
            if union.string is not None:
                value = bytes(union.string.value).decode("utf-8")
            else:
                for kind in ("bit", "real32", "natural32", "integer32"):
                    arm = getattr(union, kind)
                    if arm is not None:
                        values = arm.value.tolist()
                        value = values[0] if len(values) == 1 else values
                        break
                else:
                    raise DeviceError(f"Unsupported register value: {name}")
            result["registers"][name] = value
        # JSON null explicitly represents unavailable floating point fields.
        def clean(value):
            if isinstance(value, float) and not math.isfinite(value):
                return None
            if isinstance(value, list):
                return [clean(item) for item in value]
            if isinstance(value, dict):
                return {key: clean(item) for key, item in value.items()}
            return value
        return clean(result)
    finally:
        session.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", default="can0")
    parser.add_argument("--node-id", type=int, default=109)
    parser.add_argument("--local-node-id", type=int, default=42)
    parser.add_argument("registers", nargs="*", default=[
        "node_id", "model", "fw_rev", "arm", "calib_valid", "drv_wake",
        "get_pos", "get_current", "limits", "errors", "encoder_diag",
    ])
    args = parser.parse_args()
    with BusLock(args.channel):
        print(json.dumps(asyncio.run(inspect(args)), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
