import serial


class PySerialLink:
    """The USB serial connection to the Arduino. Used by ONE thread only."""

    def __init__(self, port: str, baud: int):
        self._port = port
        self._baud = baud
        self._ser = None

    def open(self) -> None:
        self._ser = serial.Serial(self._port, self._baud, timeout=0.01, write_timeout=1.0)

    def close(self) -> None:
        if self._ser is not None:
            try:
                self._ser.close()
            except OSError:
                pass
            self._ser = None

    def read(self) -> bytes:
        if self._ser is None:
            raise OSError("serial port is not open")
        waiting = self._ser.in_waiting
        return self._ser.read(waiting if waiting else 1)

    def write(self, data: bytes) -> None:
        if self._ser is None:
            raise OSError("serial port is not open")
        self._ser.write(data)