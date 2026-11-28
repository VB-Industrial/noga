"""Actual Noga man_cal controller against synthetic plants; no hardware access."""

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / ".upstream/RUKA3/App"


def test_p_only_calibration_finishes_both_directions_without_speed_feedback(tmp_path):
    if not APP.exists():
        pytest.skip("RUKA3 source checkout required")
    binary = tmp_path / "calibration_position"
    subprocess.run([
        "c++", "-std=c++20", "-O2", "-DRUKA3_JOINT_INDEX=6", "-DRUKA3_NOGA=1",
        f"-I{APP}", str(ROOT / "firmware/tests/noga_calibration_position.cpp"),
        str(APP / "calibration_service.cpp"), str(APP / "encoder_calibration.cpp"),
        "-o", str(binary),
    ], check=True)
    subprocess.run([str(binary)], check=True)
