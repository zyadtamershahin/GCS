import socket

from rov_gcs.admin.protocol import MAX_RESPONSE, decode, encode


def _failure(message: str) -> dict:
    return {"ok": False, "message": message, "data": {}}


class AdminClient:
    """Sends one command to the bottomside admin server. Blocking, with a timeout."""

    def __init__(self, host: str, port: int, token: str, timeout: float = 5.0):
        self._host = host
        self._port = port
        self._token = token
        self._timeout = timeout

    def send(self, command: str, **params) -> dict:
        request = {"token": self._token, "cmd": command, **params}
        try:
            with socket.create_connection((self._host, self._port), timeout=self._timeout) as sock:
                sock.sendall(encode(request))
                line = sock.makefile("rb").readline(MAX_RESPONSE)
        except OSError as exc:  # refused, unreachable, timed out, reset
            return _failure(f"cannot reach admin server at {self._host}:{self._port}: {exc}")
        try:
            return decode(line)
        except ValueError:
            return _failure("invalid response from admin server")

    def status(self) -> dict:
        return self.send("status")

    def restart_service(self, name: str) -> dict:
        return self.send("restart_service", service=name)

    def power_off(self, confirm: bool = False) -> dict:
        return self.send("power_off", confirm=confirm)

    def reboot(self, confirm: bool = False) -> dict:
        return self.send("reboot", confirm=confirm)