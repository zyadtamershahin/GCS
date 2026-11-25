import logging
import queue

from rov_gcs.core.events import AdminRequest, AdminResult
from rov_gcs.core.service import Service

log = logging.getLogger(__name__)


class AdminService(Service):
    """Turns AdminRequest events into admin-server calls and publishes AdminResult."""

    def __init__(self, bus, client):
        super().__init__("admin-client", bus)
        self._client = client
        self._requests = bus.subscribe(AdminRequest)

    def run(self) -> None:
        while not self.stopping:
            try:
                request = self._requests.get(timeout=0.2)
            except queue.Empty:
                continue
            self.bus.publish(self._execute(request))

    def _execute(self, request: AdminRequest) -> AdminResult:
        params = {}
        if request.service:
            params["service"] = request.service
        if request.confirm:
            params["confirm"] = True
        try:
            reply = self._client.send(request.command, **params)
        except Exception:
            log.exception("Admin request %s failed", request.command)
            return AdminResult(request.command, False, "internal error", service=request.service)
        return AdminResult(
            request.command,
            bool(reply.get("ok")),
            str(reply.get("message", "")),
            reply.get("data") or {},
            request.service,
        )