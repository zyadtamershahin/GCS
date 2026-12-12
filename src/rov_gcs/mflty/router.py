from dataclasses import dataclass

from rov_gcs.mnflty.protocol import Frame, MsgType


@dataclass
class _Pending:
    client_id: int
    seq: int  # the client's own sequence number
    sent_at: float


class BridgeRouter:
    """Remembers which client asked what, so replies go back to the right one.

    Each forwarded frame gets a bridge-wide sequence number from 1..255, because two
    clients may use the same numbers. Number 0 is reserved for unsolicited errors.
    """

    def __init__(self):
        self._pending = {}  # bridge seq -> _Pending
        self._clients = set()
        self._next = 1
        self.unmatched = 0

    @property
    def pending_count(self) -> int:
        return len(self._pending)

    def add_client(self, client_id: int) -> None:
        self._clients.add(client_id)

    def remove_client(self, client_id: int) -> None:
        self._clients.discard(client_id)
        for seq in [s for s, p in self._pending.items() if p.client_id == client_id]:
            del self._pending[seq]

    def _allocate(self) -> int:
        for _ in range(255):
            seq = self._next
            self._next = self._next % 255 + 1
            if seq not in self._pending:
                return seq
        oldest = min(self._pending, key=lambda s: self._pending[s].sent_at)
        del self._pending[oldest]  # 255 requests outstanding: sacrifice the oldest
        return oldest

    def forward(self, client_id: int, frame: Frame, now: float) -> Frame:
        """Register a client's request and return the frame to send to the Arduino."""
        seq = self._allocate()
        self._pending[seq] = _Pending(client_id, frame.seq, now)
        return Frame(frame.msg_type, seq, frame.payload)

    def route_reply(self, frame: Frame) -> list:
        """A frame from the Arduino -> list of (client_id, frame with the client's seq)."""
        if frame.msg_type not in (MsgType.PONG, MsgType.REPLY, MsgType.ERROR):
            return []
        if frame.msg_type == MsgType.ERROR and frame.seq == 0:
            return [(client_id, frame) for client_id in sorted(self._clients)]  # unsolicited
        pending = self._pending.pop(frame.seq, None)
        if pending is None:
            self.unmatched += 1
            return []
        return [(pending.client_id, Frame(frame.msg_type, pending.seq, frame.payload))]

    def expire(self, now: float, timeout: float) -> list:
        """Forget requests the Arduino never answered. Returns (client_id, client_seq)."""
        late = [s for s, p in self._pending.items() if now - p.sent_at > timeout]
        return [self._take(seq) for seq in late]

    def fail_all(self) -> list:
        """The serial port is gone: forget everything pending. Returns (client_id, client_seq)."""
        return [self._take(seq) for seq in list(self._pending)]

    def _take(self, seq: int) -> tuple:
        pending = self._pending.pop(seq)
        return pending.client_id, pending.seq