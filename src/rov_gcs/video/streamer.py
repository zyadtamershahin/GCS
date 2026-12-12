"""Camera streamer (R29): up to four cameras, JPEG chunks over UDP (see protocol.py)."""

import argparse
import logging
import random
import socket
import threading
import time

from rov_gcs.core.config import load_config
from rov_gcs.core.logging_setup import setup_logging
from rov_gcs.video.protocol import MAX_CAMERAS, make_packets
from rov_gcs.video.sources import OpenCvCamera, SyntheticCamera, encode_jpeg

log = logging.getLogger(__name__)


class CameraWorker(threading.Thread):
    """Captures one camera, encodes each frame and sends it. Reopens a camera that vanishes."""

    def __init__(self, camera_id, source, send, settings, session, clock=time.monotonic, wall=time.time):
        super().__init__(name=f"camera-{camera_id}", daemon=True)
        self._fps = float(settings["fps"])
        if self._fps <= 0:
            raise ValueError("fps must be positive")
        self._quality = int(settings["jpeg_quality"])
        self._chunk = int(settings["chunk_bytes"])
        self._reopen = float(settings["reopen_s"])
        self._id = camera_id
        self._source = source
        self._send = send
        self._session = session
        self._clock = clock
        self._wall = wall
        self._stop_event = threading.Event()
        self._is_open = False
        self._next_open = 0.0
        self._frame_id = 0
        self._open_warned = False
        self._send_failed = False
        self.frames_sent = 0

    def stop(self) -> None:
        self._stop_event.set()

    def capture_once(self, now: float) -> bool:
        """One capture-encode-send cycle. Returns True if a frame went out."""
        if not self._is_open and not self._open_source(now):
            return False
        image = self._source.read()
        if image is None:
            log.warning("Camera %d stopped delivering frames; will retry", self._id)
            self._close_source(now)
            return False
        capture_us = int(self._wall() * 1_000_000)
        try:
            jpeg = encode_jpeg(image, self._quality)
            packets = make_packets(self._id, self._session, self._frame_id, capture_us, jpeg, self._chunk)
        except ValueError:
            log.exception("Camera %d: cannot encode frame", self._id)
            return False
        try:
            for packet in packets:
                self._send(packet)
        except OSError as exc:
            if not self._send_failed:
                log.warning("Cannot send video: %s", exc)
            self._send_failed = True
            return False
        self._send_failed = False
        self._frame_id = (self._frame_id + 1) & 0xFFFF
        self.frames_sent += 1
        return True

    def _open_source(self, now: float) -> bool:
        if now < self._next_open:
            return False
        try:
            self._source.open()
        except OSError as exc:
            if not self._open_warned:
                log.warning("Cannot open camera %d (%s); retrying every %.1f s", self._id, exc, self._reopen)
                self._open_warned = True
            self._next_open = now + self._reopen
            return False
        self._is_open = True
        self._open_warned = False
        log.info("Camera %d open", self._id)
        return True

    def _close_source(self, now: float) -> None:
        try:
            self._source.close()
        except Exception:
            log.exception("Error closing camera %d", self._id)
        self._is_open = False
        self._next_open = now + self._reopen

    def run(self) -> None:
        period = 1.0 / self._fps
        next_t = self._clock()
        try:
            while not self._stop_event.is_set():
                try:
                    self.capture_once(self._clock())
                except Exception:
                    log.exception("Camera %d error", self._id)
                    self._stop_event.wait(0.5)
                next_t += period
                delay = next_t - self._clock()
                if delay > 0:
                    self._stop_event.wait(delay)
                else:
                    next_t = self._clock()
        finally:
            try:
                self._source.close()
            except Exception:
                log.exception("Error closing camera %d", self._id)


def build_workers(cfg: dict, make_source, send) -> list:
    """One CameraWorker per entry of video.cameras (1 to 4)."""
    video = cfg["video"]
    devices = video["cameras"]
    if not 1 <= len(devices) <= MAX_CAMERAS:
        raise ValueError(f"video.cameras must list 1 to {MAX_CAMERAS} cameras")
    session = random.getrandbits(16)
    return [
        CameraWorker(i, make_source(i, device), send, video, session)
        for i, device in enumerate(devices)
    ]


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="ROV camera streamer (runs on the bottomside)")
    parser.add_argument("--config", default="config/settings.yaml")
    parser.add_argument("--synthetic", action="store_true", help="use test-pattern cameras")
    args = parser.parse_args(argv)

    cfg = load_config(args.config)
    setup_logging(cfg["logging"]["level"], "video_streamer.log")
    video = cfg["video"]
    destination = (video["dest_host"], int(video["port"]))
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send(data: bytes) -> None:
        sock.sendto(data, destination)

    def make_source(camera_id, device):
        if args.synthetic:
            return SyntheticCamera(camera_id)
        return OpenCvCamera(device, int(video["width"]), int(video["height"]), int(video["fps"]))

    workers = build_workers(cfg, make_source, send)
    for worker in workers:
        worker.start()
    log.info("Streaming %d camera(s) to %s:%s", len(workers), *destination)
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        log.info("Streamer stopping")
    finally:
        for worker in workers:
            worker.stop()
        for worker in workers:
            worker.join(timeout=3)
        sock.close()


if __name__ == "__main__":
    main()