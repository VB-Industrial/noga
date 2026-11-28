#!/usr/bin/env python3
"""Read a real IMU through Leg and record CSV; use the IMU-only configuration."""

import argparse
import json
import math
from contextlib import closing
from dataclasses import asdict
from pathlib import Path

from leg import Config, Leg
from leg.control.signals import termination_signals
from leg.logging import CSVLogger


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", help="Optional override for the built-in USB IMU profile")
    parser.add_argument("--duration", type=float, default=30)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if not math.isfinite(args.duration) or args.duration <= 0:
        parser.error("duration must be finite and positive")
    config = Config.load(args.config) if args.config else Config.usb_imu()
    if config.motor["backend"] != "mock":
        parser.error("IMU-only experiment requires an explicit mock motor")
    with termination_signals(), CSVLogger(args.output, config) as log, Leg(config) as leg:
        with closing(leg.loop(100)) as loop:
            start = None
            previous = None
            for state in loop:
                if start is None:
                    start = state.timestamp
                log.record(state)
                imu = state.prosthetic_thigh
                key = (imu.orientation.timestamp, imu.errors)
                if key != previous:
                    print(json.dumps(asdict(imu)), flush=True)
                    previous = key
                if state.timestamp - start >= args.duration:
                    break


if __name__ == "__main__":
    main()
