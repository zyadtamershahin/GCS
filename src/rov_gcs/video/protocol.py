"""Video transport and encoding (R31): JPEG frames chunked into UDP datagrams.

Why UDP: video is real-time, so a late frame is worthless and retransmission only adds
delay. TCP would stall every frame behind one lost packet and let buffers grow when the
tether degrades, i.e. latency builds up. With UDP a loss costs one frame.
Why JPEG (MJPEG style): every frame is decodable on its own, so a loss never garbles
later frames and a camera that returns is usable at once. H.264/RTP is more efficient
but frames depend on each other, encoding loads the Pi, and it is hard to test.
Cost: more bandwidth (a few Mbit/s per 640x480 stream), fine on an Ethernet tether.
Chunks of 1200 bytes stay below the Ethernet MTU, so IP never fragments a datagram.
One port carries all cameras; the camera number is in every packet.

Datagram: MAGIC(2) CAMERA(1) SESSION(2) FRAME(2) INDEX(2) COUNT(2) CAPTURE_US(8) DATA
SESSION is random per streamer start, so a restarted streamer is recognised at once.
"""

import struct
from dataclasses import dataclass

MAGIC = b"VF"
MAX_CAMERAS = 4
HEADER = struct.Struct("!2sBHHHHQ")
DEFAULT_CHUNK = 1200


def is_newer(a: int, b: int) -> bool:
    """True if 16-bit frame number a is newer than b (handles wrap-around)."""
    return 0 < ((a - b) & 0xFFFF) < 0x8000


@dataclass(frozen=True)
class Packet:
    camera: int
    session: int
    frame_id: int
    index: int
    count: int
    capture_us: int
    data: bytes


def make_packets(camera, session, frame_id, capture_us, jpeg, chunk_bytes=DEFAULT_CHUNK) -> list:
    if not jpeg:
        raise ValueError("empty frame")
    if chunk_bytes < 1:
        raise ValueError("chunk_bytes must be at least 1")
    if not 0 <= camera < MAX_CAMERAS:
        raise ValueError(f"camera must be 0..{MAX_CAMERAS - 1}")
    chunks = [jpeg[i : i + chunk_bytes] for i in range(0, len(jpeg), chunk_bytes)]
    if len(chunks) > 0xFFFF:
        raise ValueError("frame too large for this chunk size")
    try:
        return [
            HEADER.pack(MAGIC, camera, session, frame_id, index, len(chunks), capture_us) + chunk
            for index, chunk in enumerate(chunks)
        ]
    except struct.error as exc:
        raise ValueError(str(exc)) from exc


def parse_packet(data: bytes):
    """A Packet, or None for anything that is not a valid video datagram."""
    if len(data) <= HEADER.size:
        return None
    magic, camera, session, frame_id, index, count, capture_us = HEADER.unpack_from(data)
    if magic != MAGIC or camera >= MAX_CAMERAS or count == 0 or index >= count:
        return None
    return Packet(camera, session, frame_id, index, count, capture_us, data[HEADER.size :])


class Reassembler:
    """Rebuilds one camera's JPEG frames from chunks. The newest frame always wins."""

    def __init__(self):
        self.completed = 0
        self.dropped_incomplete = 0
        self.stale = 0
        self.malformed = 0
        self._session = None
        self._reset_state()

    def _reset_state(self) -> None:
        self._current = None
        self._chunks = {}
        self._count = 0
        self._capture_us = 0
        self._last_done = None

    def add(self, packet: Packet):
        """Returns (capture_us, jpeg) when a frame completes, else None."""
        if packet.session != self._session:  # streamer restarted: forget everything
            self._reset_state()
            self._session = packet.session
        if self._last_done is not None and not is_newer(packet.frame_id, self._last_done):
            self.stale += 1  # a late chunk of a frame we already finished or skipped
            return None
        if self._current is None or is_newer(packet.frame_id, self._current):
            if self._chunks:
                self.dropped_incomplete += 1  # a newer frame started: abandon the old one
            self._current = packet.frame_id
            self._chunks = {}
            self._count = packet.count
            self._capture_us = packet.capture_us
        elif packet.frame_id != self._current:
            self.stale += 1
            return None
        if packet.count != self._count:
            self.malformed += 1
            return None
        self._chunks[packet.index] = packet.data
        if len(self._chunks) < self._count:
            return None
        jpeg = b"".join(self._chunks[i] for i in range(self._count))
        self._last_done = self._current
        self._current = None
        self._chunks = {}
        self.completed += 1
        return self._capture_us, jpeg