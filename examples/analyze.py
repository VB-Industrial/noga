#!/usr/bin/env python3
"""Offline CSV summary; does not import hardware backends or issue commands."""

import argparse
import json
import statistics

from leg.logging import replay

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("csv")
a = p.parse_args()
states = list(replay(a.csv))
if not states:
    p.error("No samples")
rates = [s.loop.actual_rate_hz for s in states if s.loop.actual_rate_hz > 0]
jitter = sorted(s.loop.jitter_s for s in states)
ages = [s.motor.position.age(s.timestamp) for s in states]
print(
    json.dumps(
        {
            "samples": len(states),
            "duration_s": states[-1].timestamp - states[0].timestamp,
            "mean_rate_hz": statistics.mean(rates) if rates else None,
            "jitter_p95_s": jitter[min(len(jitter) - 1, int(0.95 * len(jitter)))],
            "jitter_max_s": max(jitter),
            "motor_age_max_s": max(ages),
            "missed_deadlines": states[-1].loop.missed_deadlines,
            "faulted_samples": sum(s.safety.faulted for s in states),
        },
        indent=2,
    )
)
