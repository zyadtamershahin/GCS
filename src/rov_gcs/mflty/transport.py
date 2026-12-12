import socket


class TcpTransport:
    """TCP connection to the bridge. Used by ONE thread only."""

    def __init__(self, host: str, port: int):
        self._host = host
        self._port = port
        self._sock = None

    def connect(self, timeout: float) -> None:
        self.close()
        sock = socket.create_connection((self._host, self._port), timeout=timeout)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # small frames: send now
        self._sock = sock

    def send(self, data: bytes) -> None:
        if self._sock is None:
            raise OSError("not connected")
        self._sock.settimeout(1.0)
        self._sock.sendall(data)

    def recv(self, timeout: float) -> bytes:
        """Bytes that arrived within `timeout`, or b'' if none. Raises if the peer closed."""
        if self._sock is None:
            raise OSError("not connected")
        self._sock.settimeout(timeout)
        try:
            data = self._sock.recv(4096)
        except TimeoutError:
            return b""
        if not data:
            raise ConnectionError("connection closed by the bridge")
        return data

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None