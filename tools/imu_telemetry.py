#!/usr/bin/env python3
"""Record a USB-UART BNO055 using Adafruit's driver; no motor connection.

Quaternion order is w,x,y,z (BNO055 UART register order). Timestamps are
host receive times, not hardware sampling times. Fields are read sequentially.
"""

import argparse
import json
import math
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, help="Prefer /dev/serial/by-id/...")
    parser.add_argument("--duration", type=float, default=10)
    parser.add_argument("--rate", type=float, default=20)
    parser.add_argument("--output", type=Path, required=True, help="New JSONL file")
    args = parser.parse_args()
    if not all(math.isfinite(v) and v > 0 for v in (args.duration, args.rate)):
        parser.error("duration and rate must be finite and positive")

    import adafruit_bno055
    import serial

    count = errors = 0
    with args.output.open("x", encoding="utf-8") as log:
        with serial.Serial(
            args.port, 115200, timeout=0.2, write_timeout=0.2, exclusive=True
        ) as uart:
            sensor = adafruit_bno055.BNO055_UART(uart)
            start = scheduled = time.monotonic()
            while time.monotonic() - start < args.duration:
                sample = {"read_started_monotonic": time.monotonic()}
                try:
                    sample.update(
                        quaternion_wxyz=sensor.quaternion,
                        gyro_rad_s=sensor.gyro,
                        acceleration_m_s2=sensor.acceleration,
                        linear_acceleration_m_s2=sensor.linear_acceleration,
                        calibration_sys_gyro_accel_mag=sensor.calibration_status,
                    )
                    count += 1
                except (OSError, RuntimeError, ValueError, IndexError) as exc:
                    errors += 1
                    sample["error"] = str(exc)
                    uart.reset_input_buffer()
                sample["received_monotonic"] = time.monotonic()
                line = json.dumps(sample, allow_nan=False)
                log.write(line + "\n")
                print(line, flush=True)
                scheduled += 1 / args.rate
                now = time.monotonic()
                if scheduled < now:
                    scheduled = now
                time.sleep(max(0, scheduled - now))
            print(
                json.dumps(
                    {
                        "samples": count,
                        "errors": errors,
                        "successful_reads_hz": count / (time.monotonic() - start),
                    }
                )
            )


if __name__ == "__main__":
    main()
