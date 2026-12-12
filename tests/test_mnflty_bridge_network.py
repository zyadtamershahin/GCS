import socket
import time
from types import SimpleNamespace

import pytest

from rov_gcs.mnflty.bridge import MnfltyBridge
from rov_gcs.mnflty.fake_serial import FakeSerialLink
from rov_gcs.mnflty.protocol import (
    Action,
    ErrorCode,
    FrameDecoder,
    Payload,
    Status,
    command,
    encode,
    error_frame,
    ping,
    pong,
    reply,
)

CFG = {
    "mnflty": {
        "bind_host": "127.0.0.1",
        "port": 0,  # any free port
        "serial_retry_s": 0.1,
        "serial_settle_s": 0.0,
        "device_timeout_s": 1.5,
        "client_idle_s": 30.0,
    }
}


class Client:
    def __init__(self, port):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=2.0)
        self.decoder = FrameDecoder()

    def ask(self, frame):
        self.sock.sendall(encode(frame))
        return self.read_frame()

    def read_frame(self):
        while True:
            try:
                data = self.sock.recv(1024)
            except ConnectionError:
                return None
            if not data:
                return None
            frames = self.decoder.feed(data)
            if frames:
                return frames[0]

    def close(self):
        self.sock.close()


@pytest.fixture
def rig():
    link = FakeSerialLink()
    bridge = MnfltyBridge(CFG, link)
    bridge.start()
    yield SimpleNamespace(bridge=bridge, link=link, port=bridge.address[1])
    bridge.stop()


def test_two_clients_each_get_their_own_replies(rig):
    a, b = Client(rig.port), Client(rig.port)
    try:
        assert a.ask(command(5, Payload.GRIPPER_A, Action.CLOSE)) == reply(
            5, Payload.GRIPPER_A, Action.CLOSE, Status.OK
        )
        assert b.ask(command(5, Payload.PUMP_A, Action.PUMP_ON, 20)) == reply(
            5, Payload.PUMP_A, Action.PUMP_ON, Status.OK
        )
        assert a.ask(ping(6)) == pong(6)
    finally:
        a.close()
        b.close()


def test_serial_unplug_and_recovery(rig):
    client = Client(rig.port)
    try:
        assert client.ask(ping(1)) == pong(1)
        rig.link.unplug()
        assert client.ask(ping(2)) == error_frame(2, ErrorCode.NO_DEVICE)
        rig.link.plug_in()
        deadline = time.monotonic() + 3.0
        answer = None
        while time.monotonic() < deadline:
            answer = client.ask(ping(3))
            if answer == pong(3):
                break
            time.sleep(0.05)
        assert answer == pong(3)
    finally:
        client.close()


def test_a_client_leaving_does_not_disturb_the_others(rig):
    a, b = Client(rig.port), Client(rig.port)
    try:
        assert a.ask(ping(1)) == pong(1)
        a.close()
        time.sleep(0.1)
        assert b.ask(ping(2)) == pong(2)
    finally:
        b.close()


def test_garbage_from_a_client_is_ignored(rig):
    client = Client(rig.port)
    try:
        client.sock.sendall(b"\xff\x00\x13garbage" * 50)
        assert client.ask(ping(4)) == pong(4)
    finally:
        client.close()


def test_a_silent_client_is_dropped():
    cfg = {"mnflty": {**CFG["mnflty"], "client_idle_s": 0.3}}
    bridge = MnfltyBridge(cfg, FakeSerialLink())
    bridge.start()
    try:
        client = Client(bridge.address[1])
        time.sleep(1.2)
        assert client.read_frame() is None  # the bridge closed the connection
        client.close()
    finally:
        bridge.stop()