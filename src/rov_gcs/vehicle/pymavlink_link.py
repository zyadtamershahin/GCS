import logging

from pymavlink import mavutil

from rov_gcs.vehicle.messages import AckMsg, HeartbeatMsg, TelemetryMsg

log = logging.getLogger(__name__)

_WANTED = ["HEARTBEAT", "COMMAND_ACK", "VFR_HUD", "SYS_STATUS"]
_VOLTAGE_UNKNOWN = 65535


class PymavlinkLink:
    """Talks to MAVProxy/the vehicle with pymavlink. Used by ONE thread only."""

    def __init__(self, connection_string: str):
        self._connection_string = connection_string
        self._conn = None

    def open(self) -> None:
        self._conn = mavutil.mavlink_connection(self._connection_string)
        log.info("MAVLink connection opened: %s", self._connection_string)

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    # ---- receiving -------------------------------------------------------
    def recv(self, timeout: float):
        """Next useful message as a plain message object, or None."""
        if timeout > 0:
            raw = self._conn.recv_match(type=_WANTED, blocking=True, timeout=timeout)
        else:
            raw = self._conn.recv_match(type=_WANTED, blocking=False)
        return None if raw is None else self._translate(raw)

    def _mode_name(self, custom_mode: int) -> str:
        for name, number in (self._conn.mode_mapping() or {}).items():
            if number == custom_mode:
                return name
        return f"MODE_{custom_mode}"

    def _translate(self, msg):
        mav = mavutil.mavlink
        kind = msg.get_type()
        if kind == "HEARTBEAT":
            # Ignore other ground stations and non-autopilot components.
            if msg.type == mav.MAV_TYPE_GCS or msg.autopilot == mav.MAV_AUTOPILOT_INVALID:
                return None
            self._conn.target_system = msg.get_srcSystem()
            self._conn.target_component = msg.get_srcComponent()
            armed = bool(msg.base_mode & mav.MAV_MODE_FLAG_SAFETY_ARMED)
            return HeartbeatMsg(msg.get_srcSystem(), armed, self._mode_name(msg.custom_mode))
        if kind == "COMMAND_ACK":
            return AckMsg(msg.command, msg.result == mav.MAV_RESULT_ACCEPTED, msg.result)
        if kind == "VFR_HUD":
            # ArduSub reports altitude below the surface as negative.
            depth = -float(msg.alt) + 0.0
            return TelemetryMsg(depth_m=depth, heading_deg=float(msg.heading))
        if kind == "SYS_STATUS" and msg.voltage_battery != _VOLTAGE_UNKNOWN:
            return TelemetryMsg(battery_v=msg.voltage_battery / 1000.0)
        return None

    # ---- sending ---------------------------------------------------------
    def send_heartbeat(self) -> None:
        mav = mavutil.mavlink
        self._conn.mav.heartbeat_send(mav.MAV_TYPE_GCS, mav.MAV_AUTOPILOT_INVALID, 0, 0, 0)

    def send_manual_control(self, x: int, y: int, z: int, r: int) -> None:
        self._conn.mav.manual_control_send(self._conn.target_system, x, y, z, r, 0)

    def send_arm(self, arm: bool) -> None:
        self._conn.mav.command_long_send(
            self._conn.target_system,
            self._conn.target_component,
            mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM,
            0,
            1 if arm else 0,
            0, 0, 0, 0, 0, 0,
        )

    def send_mode(self, name: str) -> bool:
        """Request a flight mode by name. False if the vehicle has no such mode."""
        number = (self._conn.mode_mapping() or {}).get(name.upper())
        if number is None:
            return False
        self._conn.mav.set_mode_send(
            self._conn.target_system,
            mavutil.mavlink.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED,
            number,
        )
        return True

    def request_streams(self, rate_hz: int = 4) -> None:
        self._conn.mav.request_data_stream_send(
            self._conn.target_system,
            self._conn.target_component,
            mavutil.mavlink.MAV_DATA_STREAM_ALL,
            rate_hz,
            1,
        )