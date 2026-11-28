"""BNO055 USB-UART adapter. Sensor fusion stays on the BNO055.

No host smoothing, quaternion normalization/sign changes or mounting correction.
Quaternion, gyro and linear acceleration share one UART block and host timestamp.
Acceleration including gravity is in the same block; calibration is polled at 1 Hz.
"""

import math
import struct
import threading
import time
from dataclasses import replace
from pathlib import Path

from ...interfaces import DeviceError
from ...state import IMUState, Reading
from . import quaternion_to_rpy


class _PacedUART:
    """Space Adafruit's back-to-back register requests on the USB bridge."""

    def __init__(self, uart):
        self.uart = uart
        self._last_read = 0.0

    @property
    def baudrate(self):
        return self.uart.baudrate

    @baudrate.setter
    def baudrate(self, value):
        self.uart.baudrate = value

    @property
    def in_waiting(self):
        return self.uart.in_waiting

    def write(self, data):
        time.sleep(max(0, self._last_read + 0.003 - time.monotonic()))
        return self.uart.write(data)

    def read(self, size):
        data = self.uart.read(size)
        self._last_read = time.monotonic()
        return data

    def reset_input_buffer(self):
        self.uart.reset_input_buffer()


def _make_sensor(uart):
    import adafruit_bno055

    class Sensor(adafruit_bno055.BNO055_UART):
        """Use blocking serial reads for Bosch replies instead of busy waiting.

        Adafruit 5.4.22 waits for the full success-response size even when the
        chip has already sent a two-byte error. Native register protocol and
        initialization are unchanged; retries are bounded to three attempts.
        """

        def _transaction(self, command, length=None):
            error = "no response"
            for attempt in range(3):
                self._uart.reset_input_buffer()
                self._uart.write(command)
                header = self._uart.read(2)
                if length is None and header == b"\xee\x01":
                    return None
                if length is not None and header == bytes((0xBB, length)):
                    payload = self._uart.read(length)
                    if len(payload) == length:
                        return payload
                    error = "incomplete payload"
                else:
                    error = f"response {header.hex() or 'timeout'}"
                if attempt < 2:
                    time.sleep(0.01)
            raise OSError(f"BNO055 UART: {error}")

        def _read_register(self, register, length=1):
            payload = self._transaction(bytes((0xAA, 1, register, length)), length)
            return payload[0] if length == 1 else payload

        def _write_register(self, register, data):
            if not isinstance(data, bytes):
                data = bytes((data,))
            self._transaction(bytes((0xAA, 0, register, len(data))) + data)

    return Sensor(_PacedUART(uart))


class BNO055UART:
    def __init__(self, port=None, *, rate_hz=100, timeout_s=0.2):
        if port is not None and (not isinstance(port, str) or not port):
            raise ValueError("An explicit serial port is required")
        if not all(math.isfinite(v) and v > 0 for v in (rate_hz, timeout_s)):
            raise ValueError("rate_hz and timeout_s must be finite and positive")
        if timeout_s > 0.5:
            raise ValueError("timeout_s must not exceed 0.5")
        self.port, self.rate_hz, self.timeout_s = port, rate_hz, timeout_s
        self._latest = IMUState()
        self._thread = None
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._startup_error = None
        self._slow_due = 0.0

    def open(self):
        if self._thread is not None:
            raise DeviceError("IMU is already open")
        if self.port is None:
            ports = sorted(Path("/dev/serial/by-id").glob("usb-Silicon_Labs_CP2102*"))
            if len(ports) != 1:
                raise DeviceError(
                    f"Expected one CP2102 USB IMU, found {len(ports)}; specify port explicitly"
                )
            self.port = str(ports[0])
        self._slow_due = 0.0
        self._latest = IMUState()
        self._stop.clear()
        self._ready.clear()
        self._startup_error = None
        self._thread = threading.Thread(target=self._run, name="leg-bno055", daemon=True)
        self._thread.start()
        if not self._ready.wait(8):
            self.close()
            raise DeviceError("BNO055 initialization timed out")
        if self._startup_error is not None:
            error = self._startup_error
            self.close()
            raise DeviceError(f"BNO055 initialization failed: {error}") from error

    def _run(self):
        try:
            import serial

            with serial.Serial(
                self.port,
                115200,
                timeout=self.timeout_s,
                write_timeout=self.timeout_s,
                exclusive=True,
            ) as uart:
                sensor = _make_sensor(uart)
                # Driver resets the sensor and selects NDOF; no saved offsets loaded.
                if self._stop.wait(0.5):
                    return
                self._latest = self._sample(sensor, uart)
                self._ready.set()
                scheduled = time.monotonic()
                while True:
                    scheduled += 1 / self.rate_hz
                    if self._stop.wait(max(0, scheduled - time.monotonic())):
                        break
                    self._latest = self._sample(sensor, uart)
                    scheduled = max(scheduled, time.monotonic() - 1 / self.rate_hz)
        except Exception as exc:
            self._startup_error = exc
            self._latest = replace(self._latest, errors=(f"BNO055: {exc}",))
        finally:
            self._ready.set()

    def _sample(self, sensor, uart):
        state = self._latest
        errors = []
        try:
            # One existing-driver read: acceleration, magnetic field, gyro, Euler,
            # quaternion and linear acceleration (0x08..0x2d).
            data = sensor._read_register(0x08, 38)
            if len(data) != 38:
                raise ValueError("Incomplete BNO055 register block")
            stamp = time.monotonic()
            gyro = tuple(v * math.pi / (180 * 16) for v in struct.unpack_from("<3h", data, 12))
            q = tuple(v / 16384 for v in struct.unpack_from("<4h", data, 24))
            accel = tuple(v / 100 for v in struct.unpack_from("<3h", data, 32))
            raw = tuple(v / 100 for v in struct.unpack_from("<3h", data, 0))
            rpy = quaternion_to_rpy(q)
            state = replace(
                state,
                orientation=Reading(q, stamp, True),
                angular_velocity=Reading(gyro, stamp, True),
                linear_acceleration=Reading(accel, stamp, True),
                raw_acceleration=Reading(raw, stamp, True),
                rpy=Reading(rpy, stamp, True),
            )
        except (OSError, RuntimeError, ValueError, TypeError, IndexError, struct.error) as exc:
            errors.append(f"motion block: {exc}")
            state = replace(
                state,
                **{
                    field: replace(getattr(state, field), valid=False)
                    for field in (
                        "orientation",
                        "angular_velocity",
                        "linear_acceleration",
                        "raw_acceleration",
                        "rpy",
                    )
                },
            )
            uart.reset_input_buffer()
        if time.monotonic() >= self._slow_due:
            self._slow_due = time.monotonic() + 1
            try:
                state = replace(state, calibration=tuple(sensor.calibration_status))
            except (OSError, RuntimeError, ValueError, TypeError, IndexError) as exc:
                errors.append(f"slow telemetry: {exc}")
                state = replace(
                    state,
                    calibration=None,
                )
                uart.reset_input_buffer()
        return replace(state, errors=tuple(errors))

    def read(self):
        return self._latest

    def close(self):
        if self._thread is not None:
            self._stop.set()
            self._thread.join(4)
            if self._thread.is_alive():
                raise DeviceError("BNO055 I/O thread did not stop")
            self._thread = None
