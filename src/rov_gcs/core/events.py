from dataclasses import dataclass


@dataclass(frozen=True)
class InputState:
    """One sample of all operator input, using logical names (e.g. 'surge')."""

    axes: dict
    buttons: dict
    timestamp: float


@dataclass(frozen=True)
class DeviceStatus:
    """Controller connected/disconnected, used to notify the operator (R4)."""

    connected: bool
    name: str


@dataclass(frozen=True)
class ProfileChanged:
    name: str