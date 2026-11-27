#!/usr/bin/env python3
"""Listen to existing Heartbeat/State traffic; anonymous node, no requests or commands."""

import argparse
import asyncio
import json
import math
from contextlib import ExitStack
from pathlib import Path

from leg.service import BusLock


async def listen(channels, duration):
    import pycyphal.dsdl
    import pycyphal.presentation
    import uavcan.node
    import voltbro.foc
    from pycyphal.transport.can import CANTransport
    from pycyphal.transport.can.media.socketcan import SocketCANMedia

    samples = {}
    presentations = []

    def receive(channel, name):
        def handler(message, metadata):
            key = (channel, metadata.source_node_id, name)
            previous = samples.get(key, {})
            samples[key] = {
                "channel": channel,
                "node_id": metadata.source_node_id,
                "type": name,
                "samples": previous.get("samples", 0) + 1,
                "received_monotonic": float(metadata.timestamp.monotonic),
                "last": pycyphal.dsdl.to_builtin(message),
            }

        return handler

    try:
        for channel in channels:
            presentation = pycyphal.presentation.Presentation(
                CANTransport(SocketCANMedia(channel, 64), local_node_id=None)
            )
            presentations.append(presentation)
            for dtype, port in [(uavcan.node.Heartbeat_1_0, 7509), (voltbro.foc.State_1_0, 3811)]:
                name = str(pycyphal.dsdl.get_model(dtype))
                presentation.make_subscriber(dtype, port, queue_capacity=32).receive_in_background(
                    receive(channel, name)
                )
        await asyncio.sleep(duration)
        return {
            "passive": True,
            "duration_s": duration,
            "channels": channels,
            "streams": list(samples.values()),
        }
    finally:
        for presentation in presentations:
            presentation.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channels", nargs="+", required=True)
    parser.add_argument("--duration", type=float, default=5.0)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not math.isfinite(args.duration) or args.duration <= 0:
        parser.error("duration must be positive and finite")
    with ExitStack() as stack:
        for channel in args.channels:
            stack.enter_context(BusLock(channel))
        data = asyncio.run(listen(args.channels, args.duration))
    text = json.dumps(data, indent=2) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf-8") as file:
            file.write(text)
    print(text, end="")


if __name__ == "__main__":
    main()
