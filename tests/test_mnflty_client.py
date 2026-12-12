import time
from types import SimpleNamespace

import pytest

from rov_gcs.core.event_bus import EventBus
from rov_gcs.core.events import InputState, MnfltyStatus, PayloadRequest, PayloadResult
from rov_gcs.mnflty.client import MnfltyClient
from rov_gcs.mnflty.protocol import (
    Action,
    ErrorCode,
    FrameDecoder,
    MsgType,
    Payload,
    encode,
    error_frame,
    parse_command,
)
from rov_gcs.mnflty.simulator import SimulatedDevice

CFG = {
    "mnflty": {
        "host": "bridge",
        "port": 5000,
        "connect_timeout_s": 1.0,
        "reply_timeout_s": 2.0,
        "heartbeat_s": 0.5,
        "heartbeat_miss_limit": 3,
        "backoff_initial_s": 0.5,
        "backoff_max_s": 8.0,
    }
}


class FakeTransport:
    """Stands in for the TCP connection to the bridge, with a simulated Arduino behind it."""

    def __init__(self):
        self.reachable = True
        self.connected = False
        self.answering = True   # False: frames are swallowed, nothing comes back
        self.no_device = False  # True: the "bridge" answers NO_DEVICE to everything
        self.connect_attempts = 0
        self.sent = []
        self.device = SimulatedDevice()
        self._decoder = FrameDecoder()
        self._incoming = bytearray()

    def connect(self, timeout):
        self.connect_attempts += 1
        if not self.reachable:
            raise OSError("unreachable")
        self.connected = True
        self._decoder = FrameDecoder()
        self._incoming.clear()

    def close(self):
        self.connected = False

    def drop(self):
        """The bridge closes the connection."""
        self.connected = False

    def send(self, data):
        if not self.connected:
            raise OSError("not connected")
        for frame in self._decoder.feed(data):
            self.sent.append(frame)
            if not self.answering:
                continue
            if self.no_device:
                self._incoming.extend(encode(error_frame(frame.seq, ErrorCode.NO_DEVICE)))
                continue
            for answer in self.device.handle(frame, 0.0):
                self._incoming.extend(encode(answer))

    def recv(self, timeout):
        if not self.connected:
            raise ConnectionError("closed")
        data = bytes(self._incoming)
        self._incoming.clear()
        if not data:
            time.sleep(0.002)
        return data


def drain(q):
    items = []
    while not q.empty():
        items.append(q.get_nowait())
    return items


@pytest.fixture
def rig():
    bus = EventBus()
    transport = FakeTransport()
    return SimpleNamespace(
        bus=bus,
        transport=transport,
        client=MnfltyClient(bus, CFG, transport),
        status_q=bus.subscribe(MnfltyStatus),
        result_q=bus.subscribe(PayloadResult),
    )


def connect_up(rig):
    rig.client.step(0.0)
    rig.client.step(0.01)
    assert rig.client.state == "connected"
    drain(rig.status_q)


def pings(rig):
    return [f for f in rig.transport.sent if f.msg_type == MsgType.PING]


# ---- connection state (R27) ------------------------------------------------
def test_state_goes_disconnected_connecting_connected(rig):
    rig.client.step(0.0)
    assert [s.state for s in drain(rig.status_q)] == ["disconnected", "connecting"]
    rig.client.step(0.01)
    assert [s.state for s in drain(rig.status_q)] == ["connected"]


def test_state_is_only_published_when_it_changes(rig):
    connect_up(rig)
    for t in (0.25, 0.5, 0.75, 1.0):
        rig.client.step(t)
    assert drain(rig.status_q) == []


def test_unreachable_bridge_is_retried_with_growing_delays(rig):
    rig.transport.reachable = False
    attempts = []
    for t in (0.0, 0.49, 0.5, 1.49, 1.5, 3.49, 3.5):
        rig.client.step(t)
        attempts.append(rig.transport.connect_attempts)
    assert attempts == [1, 1, 2, 2, 3, 3, 4]
    assert rig.client.state == "disconnected"


def test_backoff_restarts_after_a_good_connection(rig):
    rig.transport.reachable = False
    rig.client.step(0.0)
    rig.client.step(0.5)
    rig.transport.reachable = True
    rig.client.step(1.5)   # third attempt succeeds
    rig.client.step(1.51)  # heartbeat answered: connected, back-off reset
    assert rig.client.state == "connected"
    rig.transport.drop()
    rig.client.step(2.0)   # link lost: the next attempt is 0.5 s away, not 4 s
    assert rig.client.state == "disconnected"
    rig.client.step(2.49)
    assert rig.transport.connect_attempts == 3
    rig.client.step(2.5)
    assert rig.transport.connect_attempts == 4


def test_client_recovers_by_itself_when_the_bridge_returns(rig):
    connect_up(rig)
    rig.transport.drop()
    rig.client.step(1.0)
    assert rig.client.state == "disconnected"
    rig.client.step(1.5)
    rig.client.step(1.51)
    assert rig.client.state == "connected"


# ---- heartbeat (R27) --------------------------------------------------------
def test_heartbeat_is_sent_periodically(rig):
    for t in (0.0, 0.25, 0.5, 0.75, 1.0):
        rig.client.step(t)
    assert len(pings(rig)) == 3  # at 0.0, 0.5 and 1.0


def test_answered_heartbeats_keep_the_link_up(rig):
    for i in range(41):
        rig.client.step(i * 0.25)
    assert rig.client.state == "connected"
    assert rig.transport.connect_attempts == 1


def test_unanswered_heartbeats_drop_the_link(rig):
    rig.transport.answering = False
    for i in range(13):  # up to t = 3.0
        rig.client.step(i * 0.25)
    assert rig.client.state == "connecting"  # two misses so far, not yet dropped
    rig.client.step(3.25)  # third miss
    assert rig.client.state == "disconnected"
    assert rig.transport.connected is False
    assert "heartbeats" in drain(rig.status_q)[-1].detail


def test_bridge_without_arduino_is_reported_as_no_device(rig):
    rig.transport.no_device = True
    rig.client.step(0.0)
    rig.client.step(0.01)
    assert rig.client.state == "no_device"
    assert rig.transport.connected is True  # the TCP link itself is healthy


# ---- commands ---------------------------------------------------------------
def test_command_round_trip(rig):
    connect_up(rig)
    rig.bus.publish(PayloadRequest(Payload.GRIPPER_A, Action.CLOSE, 50))
    rig.client.step(0.02)
    rig.client.step(0.03)
    assert drain(rig.result_q) == [PayloadResult(Payload.GRIPPER_A, Action.CLOSE, True, "ok")]
    assert rig.transport.device.action[Payload.GRIPPER_A] == Action.CLOSE
    assert rig.transport.device.power[Payload.GRIPPER_A] == 50


def test_invalid_command_is_refused_without_sending(rig):
    connect_up(rig)
    rig.bus.publish(PayloadRequest(9, Action.STOP))
    rig.client.step(0.02)
    (result,) = drain(rig.result_q)
    assert result.ok is False
    assert "UNKNOWN_PAYLOAD" in result.detail
    assert not [f for f in rig.transport.sent if f.msg_type == MsgType.COMMAND]


def test_command_while_disconnected_is_rejected_not_queued(rig):
    rig.transport.reachable = False
    rig.bus.publish(PayloadRequest(Payload.PUMP_A, Action.PUMP_ON))
    rig.client.step(0.0)
    assert drain(rig.result_q) == [PayloadResult(Payload.PUMP_A, Action.PUMP_ON, False, "not connected")]
    rig.transport.reachable = True
    rig.client.step(0.5)
    assert not [f for f in rig.transport.sent if f.msg_type == MsgType.COMMAND]


def test_unanswered_command_times_out(rig):
    connect_up(rig)
    rig.transport.answering = False
    rig.bus.publish(PayloadRequest(Payload.PUMP_A, Action.PUMP_ON))
    rig.client.step(0.02)
    rig.client.step(2.5)
    (result,) = drain(rig.result_q)
    assert (result.ok, result.detail) == (False, "no reply (timeout)")


def test_no_device_answer_fails_the_command_with_a_clear_reason(rig):
    rig.transport.no_device = True
    rig.client.step(0.0)
    rig.client.step(0.01)
    rig.bus.publish(PayloadRequest(Payload.PUMP_A, Action.PUMP_ON))
    rig.client.step(0.02)
    rig.client.step(0.03)
    (result,) = drain(rig.result_q)
    assert result.ok is False
    assert "cannot reach" in result.detail


def test_connection_loss_fails_pending_commands(rig):
    connect_up(rig)
    rig.transport.answering = False
    rig.bus.publish(PayloadRequest(Payload.GRIPPER_B, Action.OPEN))
    rig.client.step(0.02)
    rig.transport.drop()
    rig.client.step(0.03)
    (result,) = drain(rig.result_q)
    assert (result.ok, result.detail) == (False, "connection lost")
    assert rig.client.state == "disconnected"


def test_held_button_runs_the_payload_and_release_stops_it(rig):
    connect_up(rig)
    rig.bus.publish(InputState({}, {"pump_a": True}, 0.0))
    rig.client.step(0.02)
    rig.client.step(0.03)
    assert rig.transport.device.action[Payload.PUMP_A] == Action.PUMP_ON
    rig.bus.publish(InputState({}, {}, 0.1))
    rig.client.step(0.04)
    rig.client.step(0.05)
    assert rig.transport.device.action[Payload.PUMP_A] == Action.STOP


def test_stop_all_commands_every_payload(rig):
    connect_up(rig)
    rig.transport.sent.clear()
    rig.client.send_stop_all()
    stops = [parse_command(f) for f in rig.transport.sent if f.msg_type == MsgType.COMMAND]
    assert {p for p, _, _ in stops} == {1, 2, 3, 4}
    assert {a for _, a, _ in stops} == {Action.STOP}


# ---- the real thread --------------------------------------------------------
def wait_for(condition, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.01)
    return False


def test_thread_connects_works_and_stops_everything_on_shutdown(rig):
    rig.client.start()
    try:
        assert wait_for(lambda: rig.client.state == "connected")
        rig.bus.publish(PayloadRequest(Payload.PUMP_B, Action.PUMP_ON, 60))
        assert wait_for(lambda: rig.transport.device.power[Payload.PUMP_B] == 60)
    finally:
        rig.client.stop()
        rig.client.join(timeout=3)
    assert not rig.client.is_alive()
    last_four = rig.transport.sent[-4:]
    assert [f.msg_type for f in last_four] == [MsgType.COMMAND] * 4
    assert {parse_command(f)[1] for f in last_four} == {Action.STOP}


def test_settings_are_validated(rig):
    bad = {"mnflty": {**CFG["mnflty"], "heartbeat_s": 0}}
    with pytest.raises(ValueError):
        MnfltyClient(rig.bus, bad, rig.transport)