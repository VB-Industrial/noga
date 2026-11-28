#!/usr/bin/env python3
"""Gentle real-bench current test through Leg; requires explicit --run."""

import argparse
import json
import math
import time
from contextlib import closing

from leg import Leg


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true", help="enable the bench motor")
    args = parser.parse_args()
    if not args.run:
        parser.error("Use --run on the free bench to enable this test")
    with Leg() as leg:
        start_angle = leg.get_angle()
        print(json.dumps({"phase": "start", "angle_rad": start_angle}), flush=True)
        leg.enable()
        started = time.monotonic()
        next_print = started
        with closing(leg.loop(50)) as loop:
            for state in loop:
                elapsed = time.monotonic() - started
                if state.safety.faulted:
                    raise RuntimeError(str(state.safety.reasons))
                if abs(state.motor.position.value - start_angle) > 0.1:
                    leg.disable()
                    print(json.dumps({"phase": "excursion_stop", "angle_rad": state.motor.position.value}), flush=True)
                    return
                # One smooth positive/negative cycle, peak 0.02 A, then zero.
                current = 0.02 * math.sin(2 * math.pi * min(elapsed, 2) / 2)
                leg.set_current(current if elapsed < 2 else 0.0)
                if time.monotonic() >= next_print:
                    print(json.dumps({"phase": "current", "command_a": current,
                                      "angle_rad": leg.get_angle(),
                                      "velocity_rad_s": leg.get_velocity(),
                                      "current_a": leg.get_current()}), flush=True)
                    next_print = time.monotonic() + 0.2
                if elapsed >= 2:
                    break
        # Closing leg.loop() disables already. Re-enable with zero current to
        # exercise the independent watchdog rather than that cleanup path.
        leg.enable()
        leg.set_current(0.0)
        # Deliberately stop refreshing commands: the motor I/O thread must disable.
        time.sleep(0.45)
        state = leg.motor.read()
        if not state.enabled.fresh(time.monotonic(), 0.1) or state.enabled.value is not False:
            raise RuntimeError("Watchdog disable not confirmed")
        print(json.dumps({"phase": "watchdog_disabled", "enabled": False}), flush=True)


if __name__ == "__main__":
    main()
