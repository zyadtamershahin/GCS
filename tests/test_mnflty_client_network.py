import queue
import time

from rov_gcs.core.event_bus import EventBus
from rov_gcs.core.events import MnfltyStatus, PayloadRequest, PayloadResult
from rov_gcs.mnflty.bridge import MnfltyBridge
from rov_gcs.mnflty.client import MnfltyClient
from rov_gcs.mnflty.fake_serial import FakeSerialLink
from rov_gcs.mnflty.protocol import Action, Payload
from rov_gcs.mnflty.transport import TcpTransport

BRIDGE_CFG = {
    "mnflty": {
        "bind_host": "127.0.0.1",
        "port": 0,
        "serial_retry_s": 0.1,
        "serial_settle_s": 0.0,
        "device_timeout_s": 1.5,
        "client_idle_s": 30.0,
    }
}


def client_cfg(port):
    return {
        "mnflty": {
            "host": "127.0.0.1",
            "port": port,
            "connect_timeout_s": 1.0,
            "reply_timeout_s": 2.0,
            "heartbeat_s": 0.1,
            "heartbeat_miss_limit": 3,
            "backoff_initial_s": 0.1,
            "backoff_max_s": 0.3,
        }
    }


def wait_for(q, predicate, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            item = q.get(timeout=0.1)
        except queue.Empty:
            continue
        if predicate(item):
            return item
    return None


def test_client_works_with_the_real_bridge_and_reconnects_after_it_restarts():
    link = FakeSerialLink()
    bridge = MnfltyBridge(BRIDGE_CFG, link)
    bridge.start()
    port = bridge.address[1]
    bus = EventBus()
    status_q = bus.subscribe(MnfltyStatus)
    result_q = bus.subscribe(PayloadResult)
    client = MnfltyClient(bus, client_cfg(port), TcpTransport("127.0.0.1", port))
    client.start()
    second_bridge = None
    try:
        assert wait_for(status_q, lambda s: s.state == "connected")

        bus.publish(PayloadRequest(Payload.PUMP_A, Action.PUMP_ON, 40))
        result = wait_for(result_q, lambda r: True)
        assert result is not None
        assert result.ok
        assert link.device.power[Payload.PUMP_A] == 40

        bridge.stop()
        assert wait_for(status_q, lambda s: s.state == "disconnected")

        second_bridge = MnfltyBridge(BRIDGE_CFG, FakeSerialLink(), port=port)
        second_bridge.start()
        assert wait_for(status_q, lambda s: s.state == "connected")
    finally:
        client.stop()
        client.join(timeout=5)
        if second_bridge is not None:
            second_bridge.stop()
        bridge.stop()


def test_arduino_missing_is_reported_as_no_device():
    link = FakeSerialLink()
    link.available = False  # the serial port cannot be opened
    bridge = MnfltyBridge(BRIDGE_CFG, link)
    bridge.start()
    port = bridge.address[1]
    bus = EventBus()
    status_q = bus.subscribe(MnfltyStatus)
    client = MnfltyClient(bus, client_cfg(port), TcpTransport("127.0.0.1", port))
    client.start()
    try:
        assert wait_for(status_q, lambda s: s.state == "no_device")
        link.plug_in()
        assert wait_for(status_q, lambda s: s.state == "connected")
    finally:
        client.stop()
        client.join(timeout=5)
        bridge.stop()