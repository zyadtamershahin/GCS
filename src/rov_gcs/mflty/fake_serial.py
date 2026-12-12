import threading
import time

from rov_gcs.mnflty.protocol import FrameDecoder, encode
from rov_gcs.mnflty.simulator import SimulatedDevice


class FakeSerialLink:
    """Same interface as PySerialLink, but a SimulatedDevice sits at the other end."""

    def __init__(self, device=None, clock=time.monotonic):
        self.device = device or SimulatedDevice()
        self.available = True      # False: open() fails, like a missing port
        self.opened = False
        self.auto_respond = True   # False: the device receives frames but never answers
        self.open_attempts = 0
        self.written = []
        self._decoder = FrameDecoder()
        self._out = bytearray()
        self._clock = clock
        self._lock = threading.Lock()

    def open(self) -> None:
        self.open_attempts += 1
        if not self.available:
            raise OSError("port not available")
        with self._lock:
            self.opened = True
            self._decoder = FrameDecoder()
            self._out.clear()

    def close(self) -> None:
        self.opened = False

    def unplug(self) -> None:
        self.available = False
        self.opened = False

    def plug_in(self) -> None:
        self.available = True

    def inject(self, data: bytes) -> None:
        """Raw bytes appearing on the line, as if the Arduino had sent them."""
        with self._lock:
            self._out.extend(data)

    def read(self) -> bytes:
        if not self.opened:
            raise OSError("port closed")
        with self._lock:
            self.device.tick(self._clock())
            data = bytes(self._out)
            self._out.clear()
        if not data:
            time.sleep(0.002)
        return data

    def write(self, data: bytes) -> None:
        if not self.opened:
            raise OSError("port closed")
        self.written.append(data)
        if not self.auto_respond:
            return
        with self._lock:
            for frame in self._decoder.feed(data):
                for answer in self.device.handle(frame, self._clock()):
                    self._out.extend(encode(answer))