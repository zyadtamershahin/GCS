OK = "ok"
INPUT_LOST = "input_lost"
LINK_LOST = "link_lost"

ALERT_TEXT = {
    LINK_LOST: "Vehicle link lost: sending neutral commands",
    INPUT_LOST: "Operator input lost: sending neutral commands",
}


class FailsafeMonitor:
    """Decides whether the vehicle must be held at neutral."""

    def __init__(self, input_timeout: float, heartbeat_timeout: float):
        if input_timeout <= 0 or heartbeat_timeout <= 0:
            raise ValueError("timeouts must be positive")
        self._input_timeout = input_timeout
        self._hb_timeout = heartbeat_timeout
        self.state = OK

    @property
    def neutral_required(self) -> bool:
        return self.state != OK

    def update(self, now: float, last_input, last_heartbeat):
        """Return (state, changed). A time of None means 'never received'."""
        if last_heartbeat is None or now - last_heartbeat > self._hb_timeout:
            new = LINK_LOST
        elif last_input is None or now - last_input > self._input_timeout:
            new = INPUT_LOST
        else:
            new = OK
        changed = new != self.state
        self.state = new
        return new, changed