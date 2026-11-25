import time
from collections import deque

from rov_gcs.vehicle.messages import CMD_ARM_DISARM, AckMsg, HeartbeatMsg


class FakeVehicle:
    """Scriptable stand-in for PymavlinkLink that acts like a very simple ArduSub."""

    KNOWN_MODES = ("MANUAL", "STABILIZE", "ALT_HOLD")

    def __init__(self):
        self.incoming = deque()   # messages waiting to be 'received'
        self.auto_respond = True  # reply to arm/mode requests like a real vehicle
        self.armed = False
        self.mode = "MANUAL"
        self.opened = False
        self.sent_controls = []
        self.sent_arm = []
        self.sent_modes = []
        self.heartbeats_sent = 0
        self.streams_requested = 0

    def push(self, msg) -> None:
        self.incoming.append(msg)

    def heartbeat(self) -> HeartbeatMsg:
        return HeartbeatMsg(1, self.armed, self.mode)

    def open(self) -> None:
        self.opened = True

    def close(self) -> None:
        self.opened = False

    def recv(self, timeout: float):
        try:
            return self.incoming.popleft()
        except IndexError:
            if timeout > 0:
                time.sleep(min(timeout, 0.005))
            return None

    def send_heartbeat(self) -> None:
        self.heartbeats_sent += 1

    def send_manual_control(self, x, y, z, r) -> None:
        self.sent_controls.append((x, y, z, r))

    def send_arm(self, arm: bool) -> None:
        self.sent_arm.append(arm)
        if self.auto_respond:
            self.armed = arm
            self.push(AckMsg(CMD_ARM_DISARM, True, 0))
            self.push(self.heartbeat())

    def send_mode(self, name: str) -> bool:
        if name not in self.KNOWN_MODES:
            return False
        self.sent_modes.append(name)
        if self.auto_respond:
            self.mode = name
            self.push(self.heartbeat())
        return True

    def request_streams(self, rate_hz: int = 4) -> None:
        self.streams_requested += 1