from dataclasses import asdict, dataclass, field
from math import isfinite
from pathlib import Path

import yaml


@dataclass(frozen=True)
class SafetyConfig:
    # Synthetic defaults, never commissioned hardware values.
    min_position: float = -0.5
    max_position: float = 0.5
    max_velocity: float = 1.0
    max_current: float = 0.5
    max_torque: float = 1.0
    max_temperature_k: float = 333.15
    telemetry_max_age_s: float = 0.1
    command_timeout_s: float = 0.25
    require_imus: bool = False
    require_current: bool = True

    def __post_init__(self):
        for name, value in asdict(self).items():
            if name.startswith("require_"):
                if type(value) is not bool:
                    raise ValueError(f"{name} must be boolean")
            elif (
                isinstance(value, bool)
                or not isinstance(value, (float, int))
                or not isfinite(value)
            ):
                raise ValueError(f"{name} must be finite")
            elif name not in ("min_position", "max_position") and value <= 0:
                raise ValueError(f"{name} must be positive")
        if self.min_position >= self.max_position:
            raise ValueError("min_position must be less than max_position")


@dataclass(frozen=True)
class Config:
    motor: dict
    imu: dict = field(default_factory=dict)
    contact: dict = field(default_factory=lambda: {"backend": "null"})
    safety: SafetyConfig = field(default_factory=SafetyConfig)

    def __post_init__(self):
        if not isinstance(self.motor, dict) or "backend" not in self.motor:
            raise ValueError("motor.backend must be explicit: mock, ruka3 or vbdrive_readonly")
        if not isinstance(self.imu, dict) or set(self.imu) - {"prosthetic_thigh", "healthy_thigh"}:
            raise ValueError("Unknown IMU role")
        if not isinstance(self.contact, dict):
            raise ValueError("contact must be a mapping")

    def to_dict(self):
        return asdict(self)

    @classmethod
    def usb_imu(cls, *, port=None, rate_hz=100):
        """Current bench profile: USB BNO055, absent second IMU, mock motor."""
        return cls(
            motor={"backend": "mock"},
            imu={
                "prosthetic_thigh": {
                    "backend": "bno055_uart",
                    "port": port,
                    "rate_hz": rate_hz,
                }
            },
        )

    @classmethod
    def bench(cls):
        """Real G431 RUKA3 and USB IMU; context entry never enables motion."""
        config = cls.usb_imu()
        return cls(
            motor={"backend": "ruka3"},
            imu=config.imu,
            safety=SafetyConfig(min_position=-6.28318530718, max_position=6.28318530718,
                                max_velocity=12.0, max_current=2.0),
        )

    @classmethod
    def load(cls, path: str | Path):
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict) or set(data) - {"motor", "imu", "contact", "safety"}:
            raise ValueError("Invalid configuration or unknown top-level fields")
        return cls(**{**data, "safety": SafetyConfig(**data.get("safety", {}))})
