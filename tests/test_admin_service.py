from rov_gcs.admin.service import AdminService
from rov_gcs.core.event_bus import EventBus
from rov_gcs.core.events import AdminRequest, AdminResult


class FakeClient:
    def __init__(self, reply=None, error=None):
        self.calls = []
        self.reply = reply or {"ok": True, "message": "fine", "data": {"x": 1}}
        self.error = error

    def send(self, command, **params):
        self.calls.append((command, params))
        if self.error:
            raise self.error
        return self.reply


def run_one(client, request):
    bus = EventBus()
    results = bus.subscribe(AdminResult)
    service = AdminService(bus, client)
    service.start()
    try:
        bus.publish(request)
        return results.get(timeout=2)
    finally:
        service.stop()
        service.join(timeout=2)
        assert not service.is_alive()


def test_status_request_becomes_a_result():
    client = FakeClient()
    result = run_one(client, AdminRequest("status"))
    assert client.calls == [("status", {})]
    assert result == AdminResult("status", True, "fine", {"x": 1}, None)


def test_service_name_and_confirm_are_forwarded():
    client = FakeClient()
    result = run_one(client, AdminRequest("restart_service", service="bridge"))
    assert client.calls == [("restart_service", {"service": "bridge"})]
    assert result.service == "bridge"
    client = FakeClient()
    run_one(client, AdminRequest("reboot", confirm=True))
    assert client.calls == [("reboot", {"confirm": True})]


def test_failure_replies_are_passed_through():
    client = FakeClient(reply={"ok": False, "message": "unauthorized", "data": {}})
    result = run_one(client, AdminRequest("status"))
    assert (result.ok, result.message) == (False, "unauthorized")


def test_client_exception_does_not_kill_the_service():
    result = run_one(FakeClient(error=RuntimeError("boom")), AdminRequest("status"))
    assert result.ok is False
    assert result.message == "internal error"