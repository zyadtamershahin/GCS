import hmac
import logging
import platform
import threading

log = logging.getLogger(__name__)


def _reply(ok: bool, message: str, data: dict | None = None) -> dict:
    return {"ok": ok, "message": message, "data": data or {}}


def _timer_scheduler(delay: float, action) -> None:
    timer = threading.Timer(delay, action)
    timer.daemon = True
    timer.start()


class AdminCommandHandler:
    """Authenticates a request and runs one whitelisted command. No sockets here."""

    def __init__(self, token, services, control, scheduler=_timer_scheduler, action_delay=1.0):
        if not token:
            raise ValueError("admin token must not be empty")
        self._token = token.encode("utf-8")
        self._services = dict(services)  # logical name -> systemd unit
        self._control = control
        self._schedule = scheduler
        self._delay = action_delay
        self._commands = {
            "status": self._status,
            "restart_service": self._restart_service,
            "power_off": lambda r: self._power_action("power off", self._control.power_off, r),
            "reboot": lambda r: self._power_action("reboot", self._control.reboot, r),
        }

    def handle(self, request) -> dict:
        if not isinstance(request, dict):
            return _reply(False, "malformed request")
        token = request.get("token")
        if not isinstance(token, str) or not hmac.compare_digest(token.encode("utf-8"), self._token):
            log.warning("Rejected admin request: bad token")
            return _reply(False, "unauthorized")
        command = request.get("cmd")
        if not isinstance(command, str) or command not in self._commands:
            return _reply(False, "unknown command")
        log.info("Admin command: %s", command)
        try:
            return self._commands[command](request)
        except Exception:
            log.exception("Admin command %s failed", command)
            return _reply(False, "internal error")

    def _status(self, request) -> dict:
        states = {name: self._control.is_active(unit) for name, unit in self._services.items()}
        return _reply(True, "status", {"host": platform.node(), "services": states})

    def _restart_service(self, request) -> dict:
        name = request.get("service")
        if not isinstance(name, str) or name not in self._services:
            allowed = ", ".join(sorted(self._services))
            return _reply(False, f"unknown service (allowed: {allowed})")
        ok, message = self._control.restart(self._services[name])
        log.info("Restart %s: %s", name, message)
        return _reply(ok, f"{name}: {message}")

    def _power_action(self, label: str, action, request) -> dict:
        if request.get("confirm") is not True:
            return _reply(False, f"{label} requires confirm=true")

        def run() -> None:
            ok, message = action()
            log.warning("%s: %s (%s)", label, "ok" if ok else "FAILED", message)

        # Answer first, act a moment later, so the reply isn't cut off by the shutdown.
        self._schedule(self._delay, run)
        return _reply(True, f"{label} in {self._delay:g} s")