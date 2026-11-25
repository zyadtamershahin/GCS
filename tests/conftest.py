import pytest


class FakeControl:
    """Records what the admin server would have done to the system."""

    def __init__(self):
        self.states = {"mavproxy.service": "active", "camera-streamer.service": "inactive"}
        self.restarted = []
        self.powered_off = 0
        self.rebooted = 0

    def is_active(self, unit):
        return self.states.get(unit, "unknown")

    def restart(self, unit):
        self.restarted.append(unit)
        return True, "restarted"

    def power_off(self):
        self.powered_off += 1
        return True, "ok"

    def reboot(self):
        self.rebooted += 1
        return True, "ok"


@pytest.fixture
def control():
    return FakeControl()