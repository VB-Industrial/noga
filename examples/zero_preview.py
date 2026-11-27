#!/usr/bin/env python3
"""Compute the upstream VBDrive zero offset. Does not write to hardware."""

import argparse
import math

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("--reported-angle", type=float, required=True, help="Radians, corrected joint frame")
p.add_argument("--current-offset", type=float, required=True, help="Current ang_off in radians")
a = p.parse_args()
if not all(math.isfinite(v) for v in (a.reported_angle, a.current_offset)):
    p.error("Both values must be finite")
print(f"Preview only: new_ang_off = {a.current_offset - a.reported_angle:.9g} rad")
print(
    "Verify ang_enc/output encoder, mechanical zero and corrected limits before applying upstream."
)
