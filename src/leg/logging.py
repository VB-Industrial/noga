"""Bounded producer queue. Filesystem writes only in the writer thread after setup."""

import csv
import json
import platform
import queue
import threading
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from .state import (
    Command,
    ContactState,
    IMUState,
    LegState,
    LoopStats,
    MotorState,
    Reading,
    SafetyState,
)


class LoggingError(RuntimeError):
    pass


def flatten(value, prefix=""):
    out = {}
    if isinstance(value, dict):
        for key, item in value.items():
            out.update(flatten(item, f"{prefix}.{key}" if prefix else key))
    else:
        out[prefix] = (
            json.dumps(value, ensure_ascii=False) if isinstance(value, (list, tuple)) else value
        )
    return out


class CSVLogger:
    def __init__(self, directory, config, *, capacity=1024, close_timeout_s=2.0):
        if capacity <= 0 or close_timeout_s <= 0:
            raise ValueError("Logger capacity and close timeout must be positive")
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=False)
        cfg = config.to_dict() if hasattr(config, "to_dict") else config
        self._metadata = {
            "schema_version": 1,
            "created_utc": datetime.now(timezone.utc).isoformat(),
            "python": platform.python_version(),
            "config": cfg,
            "timestamps": "host monotonic seconds; device source timestamps have separate domains",
            "package": "noga-leg 0.1.0",
            "complete": False,
        }
        (self.directory / "config.json").write_text(
            json.dumps(self._metadata, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        self._queue = queue.Queue(maxsize=capacity)
        self._stop = threading.Event()
        self._error = None
        self._closed = False
        self.accepted = self.written = self.dropped = 0
        self.close_timeout_s = close_timeout_s
        self._thread = threading.Thread(target=self._write, name="leg-csv", daemon=True)
        self._thread.start()

    def record(self, state: LegState):
        if self._closed:
            raise LoggingError("Logger is closed")
        if self._error:
            raise LoggingError(f"CSV writer failed: {self._error}") from self._error
        try:
            self._queue.put_nowait(state)  # snapshots are immutable
            self.accepted += 1
        except queue.Full:
            self.dropped += 1
            raise LoggingError("CSV queue full; experiment must stop") from None

    def _write(self):
        try:
            with (self.directory / "data.csv").open("x", newline="", encoding="utf-8") as file:
                writer = None
                while not self._stop.is_set() or not self._queue.empty():
                    try:
                        state = self._queue.get(timeout=0.05)
                    except queue.Empty:
                        continue
                    data = asdict(state)
                    row = flatten(
                        {
                            **data,
                            "command": data["command"]
                            or {"timestamp": None, "mode": None, "value": None},
                        }
                    )
                    # Canonical snapshot supports lossless offline replay and schema evolution.
                    row["state_json"] = json.dumps(data, ensure_ascii=False)
                    if writer is None:
                        # Arrays use JSON cells so absent->present does not change columns.
                        writer = csv.DictWriter(file, fieldnames=sorted(row), extrasaction="ignore")
                        writer.writeheader()
                    writer.writerow(row)
                    self.written += 1
            metadata = {
                **self._metadata,
                "accepted": self.accepted,
                "written": self.written,
                "dropped": self.dropped,
                "complete": self.dropped == 0,
            }
            (self.directory / "config.json").write_text(
                json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except Exception as exc:
            self._error = exc

    def close(self):
        if not self._closed:
            self._closed = True
            self._stop.set()
            self._thread.join(self.close_timeout_s)
        if self._thread.is_alive():
            raise LoggingError("CSV writer shutdown timed out; file may be incomplete")
        if self._error:
            raise LoggingError(f"CSV writer failed: {self._error}") from self._error

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc is not None:
            self._metadata["experiment_error"] = f"{exc_type.__name__}: {exc}"
        try:
            self.close()
        except Exception as cleanup:
            if exc is None:
                raise
            exc.add_note(f"Logger cleanup failed: {cleanup}")
        return False


def _reading(data):
    if isinstance(data["value"], list):
        data = {**data, "value": tuple(data["value"])}
    return Reading(**data)


def _device(cls, data):
    values = {
        k: _reading(v) if isinstance(v, dict) and "valid" in v else v for k, v in data.items()
    }
    for key in ("errors", "calibration"):
        if key in values and values[key] is not None:
            values[key] = tuple(values[key])
    return cls(**values)


def replay(path):
    """Yield recorded snapshots without connecting to devices or issuing commands."""
    with Path(path).open(newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            data = json.loads(row["state_json"])
            data["motor"] = _device(MotorState, data["motor"])
            for name in ("prosthetic_thigh", "healthy_thigh"):
                data[name] = _device(IMUState, data[name])
            data["contact"] = _device(ContactState, data["contact"])
            s = data["safety"]
            data["safety"] = SafetyState(s["armed"], s["faulted"], tuple(s["reasons"]))
            data["command"] = Command(**data["command"]) if data["command"] else None
            data["loop"] = LoopStats(**data["loop"])
            yield LegState(**data)
