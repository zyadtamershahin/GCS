import logging
import socket
import time
from dataclasses import dataclass

import cv2
import numpy as np

from rov_gcs.core.events import CameraStatus, VideoFrame
from rov_gcs.core.service import Service
from rov_gcs.video.protocol import Reassembler, parse_packet
from rov_gcs.video.tracker import CameraTracker, LatestFrames

log = logging.getLogger(__name__)


def decode_jpeg(data: bytes):
    """A BGR image, or None if the data is corrupt."""
    return cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)


def draw_overlay(image, camera: int, fps: float, latency_ms) -> None:
    latency = "-- ms" if latency_ms is None else f"~{latency_ms:.0f} ms"
    text = f"CAM {camera}  {fps:.1f} fps  {latency}"
    cv2.putText(image, text, (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 3, cv2.LINE_AA)
    cv2.putText(image, text, (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)


@dataclass(frozen=True)
class RawFrame:
    camera: int
    jpeg: bytes
    capture_ts: float  # seconds, the streamer's wall clock


class VideoReceiver(Service):
    """Reads UDP datagrams, reassembles frames, keeps only the newest per camera."""

    def __init__(self, bus, cfg, mailbox):
        super().__init__("video-receiver", bus)
        video = cfg["video"]
        self._mailbox = mailbox
        self._reassemblers = {}
        self.bad_packets = 0
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
            self._sock.bind((video["bind_host"], int(video["port"])))
        except OSError:
            self._sock.close()
            raise
        self._sock.settimeout(0.2)

    @property
    def port(self) -> int:
        return self._sock.getsockname()[1]

    def handle_datagram(self, data: bytes) -> None:
        packet = parse_packet(data)
        if packet is None:
            self.bad_packets += 1
            return
        reassembler = self._reassemblers.setdefault(packet.camera, Reassembler())
        done = reassembler.add(packet)
        if done is not None:
            capture_us, jpeg = done
            self._mailbox.put(packet.camera, RawFrame(packet.camera, jpeg, capture_us / 1_000_000))

    def run(self) -> None:
        log.info("Video receiver listening on UDP port %d", self.port)
        try:
            while not self.stopping:
                try:
                    data, _ = self._sock.recvfrom(65535)
                except TimeoutError:
                    continue
                except OSError:
                    if self.stopping:
                        break
                    log.exception("Video receive error")
                    self.wait(0.1)
                    continue
                self.handle_datagram(data)
        finally:
            self._sock.close()
            log.info("Video receiver stopped")


class VideoDecoder(Service):
    """Decodes the newest frames, tracks FPS/latency/online state, publishes on the bus."""

    def __init__(self, bus, cfg, mailbox, clock=time.monotonic, wall=time.time):
        super().__init__("video-decoder", bus)
        video = cfg["video"]
        self._mailbox = mailbox
        self._clock = clock
        self._wall = wall
        self._overlay = bool(video["overlay"])
        self._trackers = {
            camera: CameraTracker(
                float(video["offline_after_s"]),
                float(video["fps_window_s"]),
                float(video["latency_window_s"]),
            )
            for camera in range(len(video["cameras"]))
        }
        self.decode_errors = 0

    def process(self, raw: RawFrame, now: float, wall: float) -> None:
        tracker = self._trackers.get(raw.camera)
        if tracker is None:
            return
        image = decode_jpeg(raw.jpeg)
        if image is None:
            self.decode_errors += 1
            log.debug("Corrupt frame from camera %d dropped", raw.camera)
            return
        if tracker.frame(now, wall - raw.capture_ts):
            log.info("Camera %d online", raw.camera)
            self.bus.publish(CameraStatus(raw.camera, True, wall))
        fps = tracker.fps(now)
        latency = tracker.latency_ms(now)
        if self._overlay:
            draw_overlay(image, raw.camera, fps, latency)
        self.bus.publish(VideoFrame(raw.camera, image, wall, raw.capture_ts, fps, latency))

    def poll_offline(self, now: float) -> None:
        for camera, tracker in self._trackers.items():
            if tracker.poll(now):
                log.warning("Camera %d offline (no frames)", camera)
                self.bus.publish(CameraStatus(camera, False, self._wall()))

    def run(self) -> None:
        for camera in self._trackers:  # everything starts offline until a frame arrives
            self.bus.publish(CameraStatus(camera, False, self._wall()))
        log.info("Video decoder started for %d camera(s)", len(self._trackers))
        while not self.stopping:
            try:
                for raw in self._mailbox.take(0.1):
                    self.process(raw, self._clock(), self._wall())
                self.poll_offline(self._clock())
            except Exception:
                log.exception("Video decoder error")
                self.wait(0.1)
        log.info("Video decoder stopped")


def create_viewer_services(bus, cfg) -> list:
    mailbox = LatestFrames()
    return [VideoReceiver(bus, cfg, mailbox), VideoDecoder(bus, cfg, mailbox)]