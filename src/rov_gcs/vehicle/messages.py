"""Plain messages passed from a vehicle link to the MavlinkService."""

from dataclasses import dataclass

CMD_ARM_DISARM = 400  # MAV_CMD_COMPONENT_ARM_DISARM


@dataclass(frozen=True)
class HeartbeatMsg:
    system_id: int
    armed: bool
    mode: str


@dataclass(frozen=True)
class AckMsg:
    command: int
    accepted: bool
    result: int


@dataclass(frozen=True)
class TelemetryMsg:
    """Partial update: fields that are None were not in this message."""

    depth_m: float | None = None
    heading_deg: float | None = None
    battery_v: float | None = None