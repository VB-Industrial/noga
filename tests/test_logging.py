import csv
import json
import threading

import pytest

from leg import Leg
from leg.logging import CSVLogger, LoggingError, replay
from leg.sensors.contact import MockContactSensor


def test_csv_config_and_replay(tmp_path):
    from leg.config import Config

    config = Config.load("configs/example.yaml")
    with CSVLogger(tmp_path / "run", config) as log, Leg(config) as leg:
        states = [leg.update()]
        log.record(states[-1])
        leg.enable()
        leg.set_position(0.1)
        states.append(leg.update())
        log.record(states[-1])
    assert list(replay(tmp_path / "run/data.csv")) == states
    metadata = json.loads((tmp_path / "run/config.json").read_text())
    assert metadata["config"]["motor"]["backend"] == "mock"
    assert metadata["complete"] and metadata["written"] == 2
    with (tmp_path / "run/data.csv").open() as file:
        rows = list(csv.DictReader(file))
    assert float(rows[1]["command.value"]) == 0.1
    assert "motor.current.timestamp" in rows[0]


def test_absent_sensor_becomes_present_without_lost_columns(tmp_path):
    with CSVLogger(tmp_path / "run", {}) as log, Leg("configs/example.yaml") as leg:
        log.record(leg.update())
        leg.contact = MockContactSensor(True, 5.0)
        log.record(leg.update())
    states = list(replay(tmp_path / "run/data.csv"))
    assert states[0].contact.contact.value is None
    assert states[1].contact.contact.value is True
    assert states[1].contact.load.value == 5.0


def test_overflow_is_nonblocking_and_explicit(tmp_path, monkeypatch):
    ready = threading.Event()
    release = threading.Event()

    def blocked(self):
        ready.set()
        release.wait(2)

    monkeypatch.setattr(CSVLogger, "_write", blocked)
    log = CSVLogger(tmp_path / "run", {}, capacity=1, close_timeout_s=0.01)
    assert ready.wait(1)
    try:
        with Leg("configs/example.yaml") as leg:
            log.record(leg.update())
            with pytest.raises(LoggingError, match="queue full"):
                log.record(leg.update())
        with pytest.raises(LoggingError, match="timed out"):
            log.close()
    finally:
        release.set()
        log._thread.join(1)
    assert log.dropped == 1


def test_writer_failure_propagates(tmp_path, monkeypatch):
    log = CSVLogger(tmp_path / "run", {})
    log._error = OSError("disk full")
    with Leg("configs/example.yaml") as leg:
        with pytest.raises(LoggingError, match="disk full"):
            log.record(leg.update())
    with pytest.raises(LoggingError, match="disk full"):
        log.close()


def test_cannot_overwrite_experiment(tmp_path):
    with pytest.raises(FileExistsError):
        CSVLogger(tmp_path, {})
