"""Immutable snapshots. All host timestamps use time.monotonic(), in seconds."""

from dataclasses import dataclass, field
from math import inf, isfinite
from typing import Generic, TypeVar

T = TypeVar("T")
Vector3 = tuple[float, float, float]
Quaternion = tuple[float, float, float, float]  # w, x, y, z; sensor -> world


@dataclass(frozen=True)
class Reading(Generic[T]):
    value: T | None = None
    timestamp: float | None = None
    valid: bool = False
    source_timestamp: float | None = None  # device domain; never subtract from host time

    def age(self, now: float) -> float:
        if self.timestamp is None or not isfinite(self.timestamp) or self.timestamp > now:
            return inf
        return now - self.timestamp

    def fresh(self, now: float, max_age_s: float) -> bool:
        return self.valid and self.value is not None and self.age(now) <= max_age_s


@dataclass(frozen=True)
class MotorState:
    position: Reading[float] = field(default_factory=Reading)  # rad, output shaft
    velocity: Reading[float] = field(default_factory=Reading)  # rad/s
    current: Reading[float] = field(default_factory=Reading)  # A, see adapter semantics
    torque: Reading[float] = field(default_factory=Reading)  # N m, possibly estimated
    temperature_mcu: Reading[float] = field(default_factory=Reading)  # K
    temperature_stator: Reading[float] = field(default_factory=Reading)  # K
    enabled: Reading[bool] = field(default_factory=Reading)
    mode: str | None = None  # measured only; unknown when protocol does not report it
    errors: tuple[str, ...] = ()


@dataclass(frozen=True)
class IMUState:
    orientation: Reading[Quaternion] = field(default_factory=Reading)
    angular_velocity: Reading[Vector3] = field(default_factory=Reading)  # rad/s, thigh frame
    linear_acceleration: Reading[Vector3] = field(default_factory=Reading)  # m/s², no gravity
    raw_acceleration: Reading[Vector3] = field(default_factory=Reading)
    calibration: tuple[int, ...] | None = None
    errors: tuple[str, ...] = ()
    rpy: Reading[Vector3] = field(default_factory=Reading)  # roll,pitch,yaw radians; ZYX


@dataclass(frozen=True)
class ContactState:
    contact: Reading[bool] = field(default_factory=Reading)  # None means unknown
    load: Reading[float] = field(default_factory=Reading)  # N
    source: str = "absent"
    errors: tuple[str, ...] = ()


@dataclass(frozen=True)
class Command:
    timestamp: float
    mode: str
    value: float | None = None


@dataclass(frozen=True)
class SafetyState:
    armed: bool = False
    faulted: bool = False
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class LoopStats:
    iteration: int = 0
    actual_rate_hz: float = 0.0
    previous_iteration_s: float = 0.0  # includes user body and update/logging
    jitter_s: float = 0.0  # actual start minus scheduled start
    missed_deadlines: int = 0  # cumulative skipped slots


@dataclass(frozen=True)
class LegState:
    timestamp: float
    motor: MotorState
    prosthetic_thigh: IMUState
    healthy_thigh: IMUState
    contact: ContactState
    safety: SafetyState
    command: Command | None = None
    loop: LoopStats = field(default_factory=LoopStats)
