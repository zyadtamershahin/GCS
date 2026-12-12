import logging

from rov_gcs.mnflty.bridge import BridgeCore
from rov_gcs.mnflty.fake_serial import FakeSerialLink
from rov_gcs.mnflty.protocol import (
    Action,
    ErrorCode,
    Payload,
    Status,
    command,
    encode,
    error_frame,
    ping,
    pong,
    reply,
)
from rov_gcs.mnflty.traffic import TRAFFIC_LOGGER


class FakeClient:
    def __init__(self, client_id):
        self.id = client_id
        self.sent = []

    def send(self, frame):
        self.sent.append(frame)


class ListHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


def make(settle=0.0, retry=2.0, timeout=1.5, clients=1):
    link = FakeSerialLink()
    core = BridgeCore(link, retry, settle, timeout)
    fakes = [FakeClient(i + 1) for i in range(clients)]
    for fake in fakes:
        core.client_connected(fake)
    return core, link, fakes


def test_command_round_trip():
    core, link, (client,) = make()
    core.client_frame(1, command(5, Payload.GRIPPER_A, Action.CLOSE, 50))
    core.step(0.0)
    assert client.sent == [reply(5, Payload.GRIPPER_A, Action.CLOSE, Status.OK)]
    assert link.device.action[Payload.GRIPPER_A] == Action.CLOSE
    assert link.device.power[Payload.GRIPPER_A] == 50


def test_ping_gets_a_pong():
    core, _, (client,) = make()
    core.client_frame(1, ping(9))
    core.step(0.0)
    assert client.sent == [pong(9)]


def test_two_clients_with_the_same_seq_get_their_own_replies():
    core, _, (a, b) = make(clients=2)
    core.client_frame(1, command(5, Payload.GRIPPER_A, Action.CLOSE))
    core.client_frame(2, command(5, Payload.PUMP_A, Action.PUMP_ON, 30))
    core.step(0.0)
    assert a.sent == [reply(5, Payload.GRIPPER_A, Action.CLOSE, Status.OK)]
    assert b.sent == [reply(5, Payload.PUMP_A, Action.PUMP_ON, Status.OK)]


def test_device_refusals_are_passed_to_the_client():
    core, _, (client,) = make()
    core.client_frame(1, command(3, 9, Action.STOP))
    core.step(0.0)
    assert client.sent == [reply(3, 9, Action.STOP, Status.UNKNOWN_PAYLOAD)]


def test_serial_down_gives_an_immediate_error():
    core, link, (client,) = make()
    link.available = False
    core.client_frame(1, ping(3))
    core.step(0.0)
    assert client.sent == [error_frame(3, ErrorCode.NO_DEVICE)]
    assert link.written == []


def test_serial_reconnects_after_unplug():
    core, link, (client,) = make(retry=2.0)
    core.client_frame(1, ping(1))
    core.step(0.0)
    assert client.sent == [pong(1)]

    link.unplug()
    core.client_frame(1, ping(2))
    core.step(1.0)
    assert client.sent[-1] == error_frame(2, ErrorCode.NO_DEVICE)

    link.plug_in()
    core.client_frame(1, ping(3))
    core.step(2.0)  # the next attempt is not due until 3.0
    assert client.sent[-1] == error_frame(3, ErrorCode.NO_DEVICE)

    core.client_frame(1, ping(4))
    core.step(3.1)
    assert client.sent[-1] == pong(4)
    assert link.open_attempts == 2


def test_requests_wait_for_the_arduino_to_finish_starting():
    core, _, (client,) = make(settle=2.0)
    core.client_frame(1, ping(1))
    core.step(0.0)
    assert client.sent == [error_frame(1, ErrorCode.NO_DEVICE)]
    core.client_frame(1, ping(2))
    core.step(2.1)
    assert client.sent[-1] == pong(2)


def test_pending_requests_fail_fast_when_the_port_vanishes():
    core, link, (client,) = make()
    link.auto_respond = False
    core.client_frame(1, command(7, Payload.PUMP_A, Action.PUMP_ON))
    core.step(0.0)
    assert client.sent == []
    link.unplug()
    core.step(0.1)
    assert client.sent == [error_frame(7, ErrorCode.NO_DEVICE)]


def test_unanswered_request_times_out():
    core, link, (client,) = make(timeout=1.5)
    link.auto_respond = False
    core.client_frame(1, command(7, Payload.PUMP_A, Action.PUMP_ON))
    core.step(0.0)
    core.step(1.0)
    assert client.sent == []
    core.step(2.0)
    assert client.sent == [error_frame(7, ErrorCode.NO_DEVICE)]
    assert core.pending_count == 0


def test_unsolicited_device_error_reaches_every_client():
    core, link, (a, b) = make(clients=2)
    core.step(0.0)
    link.inject(encode(error_frame(0, ErrorCode.BAD_CRC)))
    core.step(0.1)
    assert a.sent == b.sent == [error_frame(0, ErrorCode.BAD_CRC)]


def test_noise_on_the_serial_line_is_ignored():
    core, link, (client,) = make()
    core.step(0.0)
    link.inject(b"\x00\x13\x37garbage")
    core.step(0.1)
    assert client.sent == []
    core.client_frame(1, ping(1))
    core.step(0.2)
    assert client.sent == [pong(1)]


def test_clients_may_only_send_requests():
    core, link, (client,) = make()
    core.client_frame(1, pong(4))
    core.step(0.0)
    assert client.sent == [error_frame(4, ErrorCode.UNKNOWN_TYPE)]
    assert link.written == []


def test_a_departed_client_is_forgotten():
    core, link, _ = make()
    link.auto_respond = False
    core.client_frame(1, command(7, Payload.PUMP_A, Action.PUMP_ON))
    core.step(0.0)
    assert core.pending_count == 1
    core.client_gone(1)
    core.step(0.1)
    assert core.pending_count == 0


def test_all_traffic_is_logged():
    handler = ListHandler()
    logger = logging.getLogger(TRAFFIC_LOGGER)
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    try:
        core, _, _ = make()
        core.client_frame(1, command(5, Payload.GRIPPER_A, Action.CLOSE, 50))
        core.step(0.0)
    finally:
        logger.removeHandler(handler)
    text = "\n".join(handler.lines)
    for expected in (
        "client#1 -> bridge",
        "bridge -> serial",
        "serial -> bridge",
        "bridge -> client#1",
        "GRIPPER_A CLOSE",
    ):
        assert expected in text