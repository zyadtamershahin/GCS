import json
import socket
import threading

import pytest

from rov_gcs.admin.client import AdminClient
from rov_gcs.admin.handler import AdminCommandHandler
from rov_gcs.admin.server import AdminServer

SERVICES = {"bridge": "mavproxy.service", "camera": "camera-streamer.service"}
TOKEN = "secret"


@pytest.fixture
def server(control):
    handler = AdminCommandHandler(TOKEN, SERVICES, control, scheduler=lambda delay, action: action())
    srv = AdminServer(("127.0.0.1", 0), handler, client_timeout=2.0)  # port 0 = any free port
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()
    thread.join(timeout=2)


def client_for(server, token=TOKEN):
    return AdminClient("127.0.0.1", server.server_address[1], token, timeout=2.0)


def raw_exchange(server, payload: bytes) -> bytes:
    with socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=2.0) as sock:
        sock.sendall(payload)
        return sock.makefile("rb").readline()


def test_status_over_the_network(server):
    reply = client_for(server).status()
    assert reply["ok"] is True
    assert reply["data"]["services"] == {"bridge": "active", "camera": "inactive"}


def test_restart_service_over_the_network(server, control):
    assert client_for(server).restart_service("bridge")["ok"] is True
    assert control.restarted == ["mavproxy.service"]


def test_wrong_token_is_rejected(server, control):
    reply = client_for(server, token="nope").restart_service("bridge")
    assert reply["ok"] is False
    assert reply["message"] == "unauthorized"
    assert control.restarted == []


def test_power_off_needs_confirm_over_the_network(server, control):
    client = client_for(server)
    assert client.power_off()["ok"] is False
    assert control.powered_off == 0
    assert client.power_off(confirm=True)["ok"] is True
    assert control.powered_off == 1


def test_unreachable_server_gives_a_failure_not_an_exception():
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()  # nothing is listening here any more
    reply = AdminClient("127.0.0.1", port, TOKEN, timeout=1.0).status()
    assert reply["ok"] is False
    assert "cannot reach" in reply["message"]


def test_garbage_input_gets_an_error_reply(server):
    assert json.loads(raw_exchange(server, b"not json\n"))["message"] == "malformed request"
    assert json.loads(raw_exchange(server, b"[1, 2]\n"))["message"] == "malformed request"


def test_server_survives_oversized_junk(server):
    try:
        raw_exchange(server, b"x" * 10_000)
    except OSError:
        pass  # the server may close the connection before we finish sending
    assert client_for(server).status()["ok"] is True


def test_idle_connection_does_not_block_other_clients(server):
    with socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=2.0):
        assert client_for(server).status()["ok"] is True