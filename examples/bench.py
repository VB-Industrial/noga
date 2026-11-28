#!/usr/bin/env python3
"""Read the real bench through Leg. Never enables or commands movement."""

import argparse
import json
import math
import time
from contextlib import closing

from leg import Leg


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration", type=float, default=10)
    args = parser.parse_args()
    if not math.isfinite(args.duration) or args.duration <= 0:
        parser.error("duration must be finite and positive")
    count = 0
    motor_stamps = set()
    imu_stamps = set()
    with Leg() as leg, closing(leg.loop(100)) as loop:
        started = time.monotonic()
        next_print = started
        for state in loop:
            count += 1
            if state.motor.position.valid:
                motor_stamps.add(state.motor.position.timestamp)
            if state.prosthetic_thigh.orientation.valid:
                imu_stamps.add(state.prosthetic_thigh.orientation.timestamp)
            if state.timestamp >= next_print:
                print(json.dumps({
                    "angle_rad": state.motor.position.value,
                    "velocity_rad_s": state.motor.velocity.value,
                    "current_a": state.motor.current.value,
                    "enabled": state.motor.enabled.value,
                    "q_wxyz": state.prosthetic_thigh.orientation.value,
                    "rpy_rad": state.prosthetic_thigh.rpy.value,
                    "faults": state.safety.reasons,
                }), flush=True)
                next_print = state.timestamp + 0.5
            if state.timestamp - started >= args.duration:
                break
        elapsed = time.monotonic() - started
    print(json.dumps({"elapsed_s": elapsed, "loop_hz": count / elapsed,
                      "motor_observed_hz": len(motor_stamps) / elapsed,
                      "imu_observed_hz": len(imu_stamps) / elapsed}), flush=True)


if __name__ == "__main__":
    main()
