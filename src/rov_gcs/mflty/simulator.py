from rov_gcs.mnflty.protocol import (
    Action,
    ErrorCode,
    Frame,
    MsgType,
    Payload,
    Status,
    error_frame,
    parse_command,
    pong,
    reply,
    validate_command,
)


class SimulatedDevice:
    """Software model of the Arduino program, including its 2-second watchdog."""

    def __init__(self, watchdog_s: float = 2.0):
        self.action = {p: Action.STOP for p in Payload}
        self.power = {p: 0 for p in Payload}
        self._watchdog_s = watchdog_s
        self._last_valid = None

    def active(self) -> bool:
        return any(a != Action.STOP and self.power[p] > 0 for p, a in self.action.items())

    def handle(self, frame: Frame, now: float) -> list:
        """Process one valid frame and return the frames the device sends back."""
        self._last_valid = now
        if frame.msg_type == MsgType.PING:
            return [pong(frame.seq)]
        if frame.msg_type == MsgType.COMMAND:
            try:
                payload, action, param = parse_command(frame)
            except ValueError:
                return [error_frame(frame.seq, ErrorCode.BAD_LENGTH)]
            status = validate_command(payload, action, param)
            if status == Status.OK:
                self.action[Payload(payload)] = Action(action)
                self.power[Payload(payload)] = 0 if action == Action.STOP else param
            return [reply(frame.seq, payload, action, status)]
        return [error_frame(frame.seq, ErrorCode.UNKNOWN_TYPE)]

    def tick(self, now: float) -> bool:
        """Watchdog. Returns True if it just stopped everything."""
        if (
            self._last_valid is not None
            and self.active()
            and now - self._last_valid > self._watchdog_s
        ):
            for payload in Payload:
                self.action[payload] = Action.STOP
                self.power[payload] = 0
            return True
        return False