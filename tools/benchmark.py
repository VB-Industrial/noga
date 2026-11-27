#!/usr/bin/env python3
"""Measure a disabled mock Leg plus CSV on this host. No hardware is opened."""

import argparse
import json
import math
import platform
import time
from contextlib import closing
from pathlib import Path

from leg import Config, Leg
from leg.logging import CSVLogger


def summary(values):
    values = sorted(v for v in values if math.isfinite(v))
    if not values:
        return None

    def percentile(p):
        return values[round((len(values) - 1) * p)]

    return {
        "p50": percentile(0.5),
        "p95": percentile(0.95),
        "p99": percentile(0.99),
        "max": values[-1],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="configs/example.yaml")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--duration", type=float, default=10.0)
    parser.add_argument("--rates", type=float, nargs="+", default=[50.0, 100.0, 200.0])
    args = parser.parse_args()
    if (
        not math.isfinite(args.duration)
        or args.duration <= 0
        or any(not math.isfinite(r) or r <= 0 for r in args.rates)
    ):
        parser.error("duration and rates must be positive and finite")
    config = Config.load(args.config)
    if config.motor["backend"] != "mock":
        parser.error("Benchmark only accepts an explicit mock motor")
    args.output.mkdir(parents=True, exist_ok=False)
    report = {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "hardware": False,
        "runs": [],
    }
    for rate in args.rates:
        cpu_start = time.process_time()
        wall_start = time.monotonic()
        starts, durations, jitters, ages = [], [], [], []
        faults = missed = 0
        with CSVLogger(args.output / f"{rate:g}hz", config) as log, Leg(config) as leg:
            with closing(leg.loop(rate)) as loop:
                for state in loop:
                    starts.append(state.timestamp)
                    if state.loop.iteration:
                        durations.append(state.loop.previous_iteration_s)
                    jitters.append(state.loop.jitter_s)
                    ages.append(state.motor.position.age(state.timestamp))
                    faults += int(state.safety.faulted)
                    missed = state.loop.missed_deadlines
                    log.record(state)
                    if state.timestamp - starts[0] >= args.duration:
                        break
        run = {
            "target_hz": rate,
            "samples": len(starts),
            "faulted_samples": faults,
            "actual_mean_hz": (len(starts) - 1) / (starts[-1] - starts[0]),
            "iteration_s": summary(durations),
            "jitter_s": summary(jitters),
            "motor_age_s": summary(ages),
            "missed_deadlines": missed,
            "csv_written": log.written,
            "csv_dropped": log.dropped,
            "process_cpu_fraction": (time.process_time() - cpu_start)
            / (time.monotonic() - wall_start),
        }
        report["runs"].append(run)
        print(json.dumps(run), flush=True)
    (args.output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
