"""Event classes published on the event bus.

Events are frozen dataclasses: once created they cannot be changed, so it is
safe to share them between threads (R15).
"""

from dataclasses import dataclass, field


# --------------------------------------------------------------------------- #
# Phase 1: operator input
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class InputState:
    """One sample of all operator input, using logical names (e.g. 'surge')."""

    axes: dict
    buttons: dict
    timestamp: float
    hats: dict = field(default_factory=dict)  # raw D-pad values, index -> (x, y)


@dataclass(frozen=True)
class DeviceStatus:
    """Controller connected/disconnected, used to notify the operator (R4)."""

    connected: bool
    name: str


@dataclass(frozen=True)
class ProfileChanged:
    """The active mapping profile changed (R8)."""

    name: str


# --------------------------------------------------------------------------- #
# Phase 2: vehicle link (MAVLink)
# --------------------------------------------------------------------------- #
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

    # --------------------------------------------------------------------------- #
# Phase 3: MNFLTY payloads
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class PayloadRequest:
    """Ask the GCS client to send a payload command (R27)."""

    payload: int
    action: int
    param: int = 100  # power, 0..100


@dataclass(frozen=True)
class PayloadResult:
    """Outcome of a payload command, as answered by the microcontroller."""

    payload: int
    action: int
    ok: bool
    detail: str


@dataclass(frozen=True)
class MnfltyStatus:
    """State of the link to the MNFLTY bridge."""

    state: str  # "disconnected" | "connecting" | "connected" | "no_device"
    detail: str = ""
    timestamp: float = 0.0
# --------------------------------------------------------------------------- #
# Phase 3: video
# --------------------------------------------------------------------------- #
@dataclass(frozen=True, eq=False)
class VideoFrame:
    """A decoded camera picture (R30). image is a BGR numpy array."""

    camera: int
    image: object
    timestamp: float  # when it was published (wall clock)
    capture_ts: float  # when the camera captured it (streamer's wall clock)
    fps: float
    latency_ms: float | None  # approximate: delay above the best seen recently


@dataclass(frozen=True)
class CameraStatus:
    """A camera went online or offline (R32)."""

    camera: int
    online: bool
    timestamp: float = 0.0