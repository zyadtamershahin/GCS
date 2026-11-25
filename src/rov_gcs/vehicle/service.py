import logging
import queue
import time
from collections import deque
from dataclasses import dataclass

from rov_gcs.core.events import (
    Alert,
    ArmRequest,
    CommandResult,
    DeviceStatus,
    InputState,
    LinkStatus,
    ModeRequest,
    Telemetry,
    VehicleState,
)
from rov_gcs.core.service import Service
from rov_gcs.vehicle.actions import ActionTranslator
from rov_gcs.vehicle.control import NEUTRAL, to_manual_control
from rov_gcs.vehicle.failsafe import ALERT_TEXT, LINK_LOST, FailsafeMonitor
from rov_gcs.vehicle.messages import CMD_ARM_DISARM, AckMsg, HeartbeatMsg, TelemetryMsg

log = logging.getLogger(__name__)

HEARTBEAT_PERIOD = 1.0  # seconds between our own GCS heartbeats


def _drain(q):
    items = []
    while True:
        try:
            items.append(q.get_nowait())
        except queue.Empty:
            return items


@dataclass
class _Pending:
    label: str     # "arm", "disarm" or "mode:ALT_HOLD"
    kind: str      # "arm" or "mode"
    target: object  # bool for arm, mode name for mode
    deadline: float
    attempts: int = 1


class MavlinkService(Service):
    """Owns the vehicle link: heartbeat, commands, control stream, telemetry, failsafe."""

    def __init__(self, bus, cfg, link, clock=time.monotonic):
        super().__init__("mavlink", bus)
        m = cfg["mavlink"]
        rate = float(m["send_rate_hz"])
        if rate <= 0:
            raise ValueError(f"send_rate_hz must be positive, got {rate}")
        self._period = 1.0 / rate
        self._gain = float(m["gain"])
        self._command_timeout = float(m["command_timeout_s"])
        self._retries = int(m["command_retries"])
        self._link = link
        self._clock = clock
        self._failsafe = FailsafeMonitor(
            float(m["input_timeout_s"]), float(m["heartbeat_timeout_s"])
        )
        self._actions = ActionTranslator()

        # Subscribe now so nothing published before start() is lost.
        self._input_q = bus.subscribe(InputState, maxsize=200)
        self._arm_q = bus.subscribe(ArmRequest)
        self._mode_q = bus.subscribe(ModeRequest)
        self._device_q = bus.subscribe(DeviceStatus)

        self._axes = {}
        self._last_input = None
        self._last_heartbeat = None
        self._system_id = 0
        self._link_up = None
        self._telemetry = Telemetry()
        self._requests = deque()
        self._pending = None
        self._streams_requested = False
        self._next_send = None
        self._next_heartbeat = 0.0
        self._send_failed = False

    # ------------------------------------------------------------------ #
    # One cycle of non-blocking work. Public so tests can drive it directly.
    # ------------------------------------------------------------------ #
    def step(self, now: float) -> None:
        self._read_bus()
        self._update_failsafe(now)
        self._process_requests(now)
        if self._next_send is None:
            self._next_send = now
        if now >= self._next_send:
            self._send_cycle(now)
            self._next_send += self._period
            if self._next_send < now:  # more than a period late: resync, no burst
                self._next_send = now + self._period

    def handle_message(self, msg, now: float) -> None:
        if isinstance(msg, HeartbeatMsg):
            self._on_heartbeat(msg, now)
        elif isinstance(msg, AckMsg):
            self._on_ack(msg)
        elif isinstance(msg, TelemetryMsg):
            self._on_telemetry(msg, now)

    # ---- inputs from the bus ------------------------------------------ #
    def _read_bus(self) -> None:
        for state in _drain(self._input_q):
            self._axes = state.axes
            self._last_input = state.timestamp
            # Every sample is checked so no button press is ever missed.
            self._requests.extend(self._actions.process(state.buttons))
        self._requests.extend(_drain(self._arm_q))
        self._requests.extend(_drain(self._mode_q))
        for device in _drain(self._device_q):
            self.bus.publish(
                Alert("warning", "input", "Controller disconnected", active=not device.connected)
            )

    # ---- failsafe (R24) ------------------------------------------------ #
    def _update_failsafe(self, now: float) -> None:
        previous = self._failsafe.state
        state, changed = self._failsafe.update(now, self._last_input, self._last_heartbeat)
        if changed:
            if previous in ALERT_TEXT:
                self.bus.publish(Alert("critical", "failsafe", ALERT_TEXT[previous], active=False))
            if state in ALERT_TEXT:
                self.bus.publish(Alert("critical", "failsafe", ALERT_TEXT[state]))
        link_up = state != LINK_LOST
        if link_up != self._link_up:
            self._link_up = link_up
            self.bus.publish(LinkStatus(link_up, now, self._system_id))
            if not link_up:
                self._streams_requested = False  # ask for streams again on reconnect

    # ---- messages from the vehicle (R20, R21, R23) -------------------- #
    def _on_heartbeat(self, msg: HeartbeatMsg, now: float) -> None:
        self._last_heartbeat = now
        self._system_id = msg.system_id
        self.bus.publish(VehicleState(msg.armed, msg.mode, now))
        if not self._streams_requested:
            self._safe_send(self._link.request_streams)
            self._streams_requested = True
        pending = self._pending
        if pending is None:
            return
        if pending.kind == "arm" and msg.armed == pending.target:
            word = "armed" if msg.armed else "disarmed"
            self._finish(True, f"heartbeat confirms {word}")
        elif pending.kind == "mode" and msg.mode == pending.target:
            self._finish(True, f"heartbeat confirms mode {msg.mode}")

    def _on_ack(self, msg: AckMsg) -> None:
        pending = self._pending
        if pending is None or pending.kind != "arm" or msg.command != CMD_ARM_DISARM:
            return
        if msg.accepted:
            self._finish(True, "COMMAND_ACK accepted")
        else:
            self._finish(False, f"rejected by vehicle (result {msg.result})")

    def _on_telemetry(self, msg: TelemetryMsg, now: float) -> None:
        old = self._telemetry
        self._telemetry = Telemetry(
            depth_m=old.depth_m if msg.depth_m is None else msg.depth_m,
            heading_deg=old.heading_deg if msg.heading_deg is None else msg.heading_deg,
            battery_v=old.battery_v if msg.battery_v is None else msg.battery_v,
            timestamp=now,
        )
        self.bus.publish(self._telemetry)

    # ---- arm / disarm / mode with confirmation (R21) ------------------ #
    def _process_requests(self, now: float) -> None:
        if self._pending is not None and now >= self._pending.deadline:
            self._on_timeout(now)
        if self._pending is None and self._requests:
            self._begin(self._requests.popleft(), now)

    def _begin(self, request, now: float) -> None:
        if isinstance(request, ArmRequest):
            kind, target = "arm", request.arm
            label = "arm" if request.arm else "disarm"
        else:
            kind, target = "mode", request.mode.upper()
            label = f"mode:{target}"
        if self._failsafe.state == LINK_LOST:
            self._publish_result(label, False, "no vehicle link")
            return
        if kind == "arm" and target and self._failsafe.neutral_required:
            self._publish_result(label, False, "refused: failsafe active")
            return
        pending = _Pending(label, kind, target, now + self._command_timeout)
        if not self._transmit(pending):
            self._publish_result(label, False, "unknown flight mode")
            return
        self._pending = pending

    def _transmit(self, pending: _Pending) -> bool:
        try:
            if pending.kind == "arm":
                self._link.send_arm(pending.target)
                return True
            return self._link.send_mode(pending.target)
        except OSError:
            log.exception("Could not send %s; will retry", pending.label)
            return True

    def _on_timeout(self, now: float) -> None:
        pending = self._pending
        if pending.attempts < self._retries:
            pending.attempts += 1
            pending.deadline = now + self._command_timeout
            log.warning(
                "No response to %s; retry %d/%d", pending.label, pending.attempts, self._retries
            )
            self._transmit(pending)
        else:
            self._finish(False, f"no response after {pending.attempts} attempts")

    def _finish(self, ok: bool, detail: str) -> None:
        label = self._pending.label
        self._pending = None
        self._publish_result(label, ok, detail)

    def _publish_result(self, label: str, ok: bool, detail: str) -> None:
        log.log(logging.INFO if ok else logging.WARNING, "%s: %s", label, detail)
        self.bus.publish(CommandResult(label, ok, detail))

    # ---- steady output (R22, R24) -------------------------------------- #
    def _send_cycle(self, now: float) -> None:
        if now >= self._next_heartbeat:
            self._next_heartbeat = now + HEARTBEAT_PERIOD
            self._safe_send(self._link.send_heartbeat)
        if self._failsafe.neutral_required:
            x, y, z, r = NEUTRAL
        else:
            x, y, z, r = to_manual_control(self._axes, self._gain)
        self._safe_send(self._link.send_manual_control, x, y, z, r)

    def _safe_send(self, send, *args) -> None:
        try:
            send(*args)
            self._send_failed = False
        except OSError:
            if not self._send_failed:  # log once, not 20 times a second
                log.exception("MAVLink send failed")
            self._send_failed = True

    # ---- thread -------------------------------------------------------- #
    def _open_link(self) -> bool:
        failed = False
        while not self.stopping:
            try:
                self._link.open()
            except Exception:
                log.exception("Cannot open MAVLink connection; retrying")
                failed = True
                self.bus.publish(Alert("critical", "mavlink", "Cannot open MAVLink connection"))
                if self.wait(2.0):
                    break
            else:
                if failed:
                    self.bus.publish(
                        Alert("critical", "mavlink", "Cannot open MAVLink connection", active=False)
                    )
                return True
        return False

    def _cycle(self) -> None:
        now = self._clock()
        wait = 0.0 if self._next_send is None else max(0.0, min(0.01, self._next_send - now))
        try:
            msg = self._link.recv(wait)
            handled = 0
            while msg is not None and handled < 100:
                self.handle_message(msg, self._clock())
                handled += 1
                msg = self._link.recv(0.0)
            self.step(self._clock())
        except Exception:
            log.exception("MAVLink service error")
            self.wait(0.05)  # avoid a tight error loop

    def _shutdown(self) -> None:
        for _ in range(3):  # leave the vehicle at neutral
            self._safe_send(self._link.send_manual_control, *NEUTRAL)
        try:
            self._link.close()
        except Exception:
            log.exception("Error closing MAVLink link")
        log.info("MAVLink service stopped")

    def run(self) -> None:
        if not self._open_link():
            return
        log.info("MAVLink service running (%.0f Hz control)", 1.0 / self._period)
        try:
            while not self.stopping:
                self._cycle()
        finally:
            self._shutdown()