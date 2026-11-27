import math
import time
from dataclasses import replace

from ..state import LoopStats


def periodic(leg, rate_hz=100, *, clock=time.monotonic, sleep=time.sleep):
    if not math.isfinite(rate_hz) or rate_hz <= 0:
        raise ValueError("rate_hz must be finite and positive")
    period = 1.0 / rate_hz
    scheduled = clock()
    previous_start = None
    previous_duration = 0.0
    missed = iteration = 0
    try:
        while True:
            delay = scheduled - clock()
            if delay > 0:
                sleep(delay)
            start = clock()
            stats = LoopStats(
                iteration=iteration,
                actual_rate_hz=(
                    1.0 / (start - previous_start)
                    if previous_start is not None and start > previous_start
                    else 0.0
                ),
                previous_iteration_s=previous_duration,
                jitter_s=start - scheduled,
                missed_deadlines=missed,
            )
            state = replace(leg.update(), loop=stats)
            yield state
            # Time spent in the caller's research algorithm is included here.
            end = clock()
            previous_duration = end - start
            previous_start = start
            scheduled += period
            if end > scheduled:
                skipped = math.ceil((end - scheduled) / period)
                missed += skipped
                scheduled += skipped * period
            iteration += 1
    finally:
        leg.stop()
