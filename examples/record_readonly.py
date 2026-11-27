#!/usr/bin/env python3
"""Record real telemetry with motor disabled. Requires commissioned hardware config."""

import argparse
from contextlib import closing
from pathlib import Path

from leg import Config, Leg
from leg.control.signals import termination_signals
from leg.logging import CSVLogger

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("--config", required=True)
p.add_argument("--output", type=Path, required=True)
p.add_argument("--duration", type=float, default=5.0)
a = p.parse_args()
config = Config.load(a.config)
if config.motor["backend"] != "vbdrive_readonly":
    p.error("Use an explicit vbdrive_readonly configuration")
with termination_signals(), CSVLogger(a.output, config) as log, Leg(config) as leg:
    with closing(leg.loop(100)) as loop:
        start = None
        for state in loop:
            if start is None:
                start = state.timestamp
            log.record(state)
            if state.timestamp - start >= a.duration:
                break
