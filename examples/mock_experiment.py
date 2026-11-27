#!/usr/bin/env python3
"""Synthetic stand experiment. Never connects to a physical motor."""

import argparse
import math
from contextlib import closing
from pathlib import Path

from leg import Config, Leg, SafetyError
from leg.control.signals import termination_signals
from leg.logging import CSVLogger, replay


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config", default="configs/example.yaml")
    p.add_argument(
        "--scenario",
        choices=["telemetry", "imus", "positions", "sine", "record", "disabled-walk", "replay"],
        default="telemetry",
    )
    p.add_argument("--duration", type=float, default=2.0)
    p.add_argument("--rate-hz", type=float, default=100.0)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--input", type=Path, help="Recorded data.csv for synthetic trajectory replay")
    args = p.parse_args()
    if not math.isfinite(args.duration) or args.duration <= 0:
        p.error("duration must be positive and finite")
    cfg = Config.load(args.config)
    if cfg.motor["backend"] != "mock":
        p.error("This example only accepts an explicit mock motor")
    trajectory = []
    if args.scenario == "replay":
        if args.input is None:
            p.error("--input required for replay")
        previous = None
        for state in replay(args.input):
            reading = state.motor.position
            value = reading.value
            if (
                not reading.valid
                or value is None
                or not math.isfinite(value)
                or not cfg.safety.min_position <= value <= cfg.safety.max_position
            ):
                p.error("Trajectory contains missing, invalid or out-of-range positions")
            if previous:
                dt = state.timestamp - previous[0]
                if dt <= 0 or abs(value - previous[1]) / dt > cfg.safety.max_velocity:
                    p.error("Trajectory timestamps or implied velocity violate limits")
            trajectory.append((state.timestamp, value))
            previous = trajectory[-1]
        if not trajectory:
            p.error("Empty trajectory")
        start = trajectory[0][0]
        trajectory = [(t - start, value) for t, value in trajectory]
    active = args.scenario in ("positions", "sine", "replay")
    with termination_signals(), CSVLogger(args.output, cfg) as log, Leg(cfg) as leg:
        if active:
            leg.enable()
        first = None
        index = 0
        with closing(leg.loop(args.rate_hz)) as loop:
            for state in loop:
                if first is None:
                    first = state.timestamp
                elapsed = state.timestamp - first
                if state.safety.faulted:
                    raise SafetyError("; ".join(state.safety.reasons))
                log.record(state)
                if elapsed >= args.duration:
                    break
                if args.scenario == "positions":
                    leg.set_position(0.1 if int(elapsed) % 2 == 0 else -0.1)
                elif args.scenario == "sine":
                    leg.set_position(0.1 * math.sin(2 * math.pi * 0.2 * elapsed))
                elif args.scenario == "replay":
                    while index + 1 < len(trajectory) and trajectory[index + 1][0] <= elapsed:
                        index += 1
                    leg.set_position(trajectory[index][1])
                # disabled-walk is synthetic data, not a human walking recording.
        print(f"MOCK ONLY: recorded {log.accepted} rows in {args.output}")


if __name__ == "__main__":
    main()
