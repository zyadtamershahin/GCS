@dataclass(frozen=True)
class LinkStatus:
    """Heartbeat link to the flight controller went up or down (R20)."""

    connected: bool
    timestamp: float
    system_id: int = 0


@dataclass(frozen=True)
class VehicleState:
    """Armed state and flight mode, taken from the heartbeat (R23)."""

    armed: bool
    mode: str
    timestamp: float


@dataclass(frozen=True)
class Telemetry:
    """Sensor readings. None means 'not received yet' (R23)."""

    depth_m: float | None = None
    heading_deg: float | None = None
    battery_v: float | None = None
    timestamp: float = 0.0


@dataclass(frozen=True)
class ArmRequest:
    arm: bool  # True = arm, False = disarm


@dataclass(frozen=True)
class ModeRequest:
    mode: str  # e.g. "MANUAL", "STABILIZE", "ALT_HOLD"


@dataclass(frozen=True)
class CommandResult:
    """Outcome of an arm/disarm/mode request, confirmed by the vehicle (R21)."""

    command: str
    ok: bool
    detail: str


@dataclass(frozen=True)
class Alert:
    """Operator alert. active=False clears a previously raised alert (R24)."""

    level: str  # "info" | "warning" | "critical"
    source: str
    message: str
    active: bool = True