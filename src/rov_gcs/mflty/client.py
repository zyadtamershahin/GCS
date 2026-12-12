"""GCS-side MNFLTY client (R27).

States: "disconnected" (no TCP, retrying), "connecting" (TCP up, waiting for the first
heartbeat answer), "connected" (heartbeat answered by the Arduino) and "no_device"
(the bridge answers but cannot reach the Arduino).
"""

import logging
import queue
import time
from dataclasses import dataclass

from rov_gcs.core.events import InputState, MnfltyStatus, PayloadRequest, PayloadResult
from rov_gcs.core.service import Service
from rov_gcs.mnflty.actions import PayloadButtons
from rov_gcs.mnflty.backoff import Backoff
from rov_gcs.mnflty.protocol import (
    Action,
    ErrorCode,
    FrameDecoder,
    MsgType,
    Payload,
    Status,
    command,
    encode,
    parse_reply,
    ping,
    validate_command,
)

log = logging.getLogger(__name__)

RECV_TIMEOUT = 0.02  # seconds the loop waits for incoming bytes (also paces the loop)


def _drain(q):
    items = []
    while True:
        try:
            items.append(q.get_nowait())
        except queue.Empty:
            return items


def _name(enum_class, value: int) -> str:
    try:
        return enum_class(value).name
    except ValueError:
        return f"code {value}"


@dataclass
class _Pending:
    kind: str  # "heartbeat" or "command"
    sent_at: float
    request: PayloadRequest | None = None


class MnfltyClient(Service):
    """Owns the connection to the bridge: heartbeat, commands, reconnect with back-off."""

    def __init__(self, bus, cfg, transport, clock=time.monotonic):
        super().__init__("mnflty-client", bus)
        m = cfg["mnflty"]
        self._transport = transport
        self._clock = clock
        self._host = str(m["host"])
        self._port = int(m["port"])
        self._connect_timeout = float(m["connect_timeout_s"])
        self._reply_timeout = float(m["reply_timeout_s"])
        self._heartbeat_s = float(m["heartbeat_s"])
        self._miss_limit = int(m["heartbeat_miss_limit"])
        if self._reply_timeout <= 0 or self._heartbeat_s <= 0 or self._miss_limit < 1:
            raise ValueError("timeouts and heartbeat_s must be positive, miss limit at least 1")
        self._backoff = Backoff(float(m["backoff_initial_s"]), float(m["backoff_max_s"]))

        # Subscribe now so nothing published before start() is lost.
        self._request_q = bus.subscribe(PayloadRequest, maxsize=100)
        self._input_q = bus.subscribe(InputState, maxsize=200)
        self._buttons = PayloadButtons()

        self._state = None
        self._tcp_up = False
        self._decoder = FrameDecoder()
        self._pending = {}  # seq -> _Pending
        self._next_seq = 1
        self._next_attempt = 0.0
        self._next_heartbeat = 0.0
        self._misses = 0
        self._failures = 0

    @property
    def state(self):
        return self._state

    # ------------------------------------------------------------------ #
    # One cycle of work. Public so tests can drive it with a fake clock.
    # ------------------------------------------------------------------ #
    def step(self, now: float) -> None:
        if self._state is None:
            self._set_state("disconnected", "starting", now)
        requests = self._collect_requests()
        if not self._tcp_up:
            self._try_connect(now)
        if self._tcp_up:
            self._read(now)
        if not self._tcp_up:
            for request in requests:
                self._publish_result(request, False, "not connected")
            return
        for request in requests:
            self._send_command(request, now)
        self._expire(now)
        self._heartbeat(now)

    def _collect_requests(self) -> list:
        requests = _drain(self._request_q)
        for state in _drain(self._input_q):
            requests.extend(self._buttons.process(state.buttons))
        return requests

    # ---- connection --------------------------------------------------- #
    def _try_connect(self, now: float) -> None:
        if now < self._next_attempt:
            return
        try:
            self._transport.connect(self._connect_timeout)
        except OSError as exc:
            delay = self._backoff.next_delay()
            self._next_attempt = now + delay
            level = logging.WARNING if self._failures == 0 else logging.DEBUG
            log.log(level, "Cannot connect to %s:%s: %s", self._host, self._port, exc)
            self._failures += 1
            self._set_state(
                "disconnected",
                f"cannot connect to {self._host}:{self._port} ({exc}); retrying in {delay:.1f} s",
                now,
            )
            return
        self._failures = 0
        self._tcp_up = True
        self._decoder = FrameDecoder()
        self._pending.clear()
        self._misses = 0
        self._next_heartbeat = now  # ping straight away
        self._set_state("connecting", "TCP connected; waiting for the first heartbeat answer", now)

    def _drop(self, now: float, reason: str) -> None:
        self._transport.close()
        self._tcp_up = False
        self._fail_pending("connection lost")
        self._failures = 0
        delay = self._backoff.next_delay()
        self._next_attempt = now + delay
        log.warning("MNFLTY link lost: %s", reason)
        self._set_state("disconnected", f"{reason}; retrying in {delay:.1f} s", now)

    def _set_state(self, state: str, detail: str, now: float) -> None:
        if state == self._state:
            return
        self._state = state
        log.info("MNFLTY %s: %s", state, detail)
        self.bus.publish(MnfltyStatus(state, detail, now))

    # ---- receiving ----------------------------------------------------- #
    def _read(self, now: float) -> None:
        try:
            data = self._transport.recv(RECV_TIMEOUT)
        except OSError as exc:  # includes ConnectionError
            self._drop(now, f"connection lost ({exc})")
            return
        for frame in self._decoder.feed(data):
            self._on_frame(frame, now)

    def _on_frame(self, frame, now: float) -> None:
        if frame.msg_type == MsgType.PONG:
            pending = self._pending.pop(frame.seq, None)
            if pending is not None and pending.kind == "heartbeat":
                self._misses = 0
                self._backoff.reset()
                self._set_state("connected", "heartbeat answered", now)
        elif frame.msg_type == MsgType.REPLY:
            pending = self._pending.pop(frame.seq, None)
            if pending is not None and pending.kind == "command":
                self._on_reply(frame, pending)
        elif frame.msg_type == MsgType.ERROR and frame.payload:
            self._on_error(frame, now)

    def _on_reply(self, frame, pending: _Pending) -> None:
        try:
            payload, action, status = parse_reply(frame)
        except ValueError:
            self._publish_result(pending.request, False, "malformed reply")
            return
        ok = status == Status.OK
        detail = "ok" if ok else _name(Status, status)
        self.bus.publish(PayloadResult(payload, action, ok, detail))

    def _on_error(self, frame, now: float) -> None:
        code = frame.payload[0]
        pending = self._pending.pop(frame.seq, None) if frame.seq else None
        if pending is None:
            log.warning("Unsolicited error from the bridge or device: %s", _name(ErrorCode, code))
            return
        if code == ErrorCode.NO_DEVICE:
            self._misses = 0  # the bridge itself answered, so the TCP link is healthy
            self._backoff.reset()
            self._set_state("no_device", "the bridge cannot reach the Arduino", now)
            detail = "bridge cannot reach the Arduino"
        else:
            detail = f"device error: {_name(ErrorCode, code)}"
        if pending.kind == "command":
            self._publish_result(pending.request, False, detail)

    # ---- sending ------------------------------------------------------- #
    def _allocate_seq(self):
        for _ in range(255):
            seq = self._next_seq
            self._next_seq = self._next_seq % 255 + 1  # 1..255; 0 is for unsolicited errors
            if seq not in self._pending:
                return seq
        return None

    def _send(self, frame, now: float) -> bool:
        try:
            self._transport.send(encode(frame))
        except OSError as exc:
            self._drop(now, f"send failed ({exc})")
            return False
        return True

    def _send_command(self, request: PayloadRequest, now: float) -> None:
        status = validate_command(request.payload, request.action, request.param)
        if status != Status.OK:
            self._publish_result(request, False, f"refused locally: {status.name}")
            return
        seq = self._allocate_seq()
        if seq is None:
            self._publish_result(request, False, "too many unanswered requests")
            return
        self._pending[seq] = _Pending("command", now, request)
        # On a send failure the link is dropped, which also fails this pending request.
        self._send(command(seq, request.payload, request.action, request.param), now)

    def _heartbeat(self, now: float) -> None:
        if now < self._next_heartbeat:
            return
        self._next_heartbeat = now + self._heartbeat_s
        seq = self._allocate_seq()
        if seq is None:
            return
        self._pending[seq] = _Pending("heartbeat", now)
        self._send(ping(seq), now)

    def _expire(self, now: float) -> None:
        late = [s for s, p in self._pending.items() if now - p.sent_at > self._reply_timeout]
        for seq in late:
            pending = self._pending.pop(seq)
            if pending.kind == "command":
                self._publish_result(pending.request, False, "no reply (timeout)")
            else:
                self._misses += 1
                log.warning("Heartbeat unanswered (%d/%d)", self._misses, self._miss_limit)
        if self._misses >= self._miss_limit:
            self._drop(now, f"{self._miss_limit} heartbeats in a row went unanswered")

    # ---- results ------------------------------------------------------- #
    def _publish_result(self, request: PayloadRequest, ok: bool, detail: str) -> None:
        log.log(
            logging.INFO if ok else logging.WARNING,
            "Payload %s action %s: %s",
            request.payload,
            request.action,
            detail,
        )
        self.bus.publish(PayloadResult(request.payload, request.action, ok, detail))

    def _fail_pending(self, detail: str) -> None:
        for pending in self._pending.values():
            if pending.kind == "command":
                self._publish_result(pending.request, False, detail)
        self._pending.clear()

    # ---- shutdown and thread ------------------------------------------- #
    def send_stop_all(self) -> None:
        """Best effort: tell every payload to stop. The Arduino watchdog is the backup."""
        if not self._tcp_up:
            return
        now = self._clock()
        for payload in Payload:
            seq = self._allocate_seq()
            if seq is None or not self._send(command(seq, payload, Action.STOP, 0), now):
                return

    def run(self) -> None:
        log.info("MNFLTY client started (bridge at %s:%s)", self._host, self._port)
        try:
            while not self.stopping:
                try:
                    self.step(self._clock())
                except Exception:
                    log.exception("MNFLTY client error")
                    self.wait(0.1)
                if not self._tcp_up:
                    self.wait(0.05)  # idle between connection attempts
        finally:
            try:
                self.send_stop_all()
            except Exception:
                log.exception("Could not send the shutdown STOP commands")
            self._transport.close()
            log.info("MNFLTY client stopped")
            