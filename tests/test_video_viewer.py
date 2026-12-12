import socket
import time

import numpy as np
import pytest

from rov_gcs.core.event_bus import EventBus
from rov_gcs.core.events import CameraStatus, VideoFrame
from rov_gcs.video.sources import SyntheticCamera, encode_jpeg
from rov_gcs.video.streamer import build_workers
from rov_gcs.video.tracker import LatestFrames
from rov_gcs.video.viewer import RawFrame, VideoDecoder, create_viewer_services, decode_jpeg

VIDEO = {
    "cameras": [0, 1],
    "bind_host": "127.0.0.1",
    "port": 0,
    "offline_after_s": 0.6,
    "fps_window_s": 2.0,
    "latency_window_s": 10.0,
    "overlay": True,
    "fps": 25,
    "jpeg_quality": 70,
    "chunk_bytes": 1200,
    "reopen_s": 0.1,
}


def jpeg(camera=0):
    source = SyntheticCamera(camera, 160, 120)
    source.open()
    return encode_jpeg(source.read(), 70)


def rig(overlay=True):
    bus = EventBus()
    decoder = VideoDecoder(bus, {"video": {**VIDEO, "overlay": overlay}}, LatestFrames())
    return decoder, bus.subscribe(VideoFrame, maxsize=200), bus.subscribe(CameraStatus, maxsize=200)


def drain(q):
    items = []
    while not q.empty():
        items.append(q.get_nowait())
    return items


def test_first_frame_marks_the_camera_online_and_is_published():
    decoder, frames, status = rig()
    decoder.process(RawFrame(0, jpeg(), 100.0), now=1.0, wall=100.1)
    assert [(s.camera, s.online) for s in drain(status)] == [(0, True)]
    (frame,) = drain(frames)
    assert frame.camera == 0
    assert frame.image.shape == (120, 160, 3)
    assert frame.capture_ts == 100.0


def test_fps_and_latency_are_reported():
    decoder, frames, _ = rig()
    data = jpeg()
    for i in range(10):
        decoder.process(RawFrame(0, data, 100.0 + i * 0.05), now=i * 0.05, wall=100.1 + i * 0.05)
    assert drain(frames)[-1].fps == pytest.approx(20.0)
    decoder.process(RawFrame(0, data, 100.5), now=0.5, wall=100.8)  # this one took 0.2 s longer
    last = drain(frames)[-1]
    assert last.latency_ms == pytest.approx(40.0, abs=1.0)


def test_overlay_is_drawn_only_when_enabled():
    data = jpeg()
    plain = decode_jpeg(data)
    with_overlay, frames_on, _ = rig(overlay=True)
    without, frames_off, _ = rig(overlay=False)
    with_overlay.process(RawFrame(0, data, 1.0), now=1.0, wall=1.1)
    without.process(RawFrame(0, data, 1.0), now=1.0, wall=1.1)
    assert not np.array_equal(drain(frames_on)[0].image, plain)
    assert np.array_equal(drain(frames_off)[0].image, plain)


def test_camera_goes_offline_and_recovers_by_itself():
    decoder, _, status = rig()
    data = jpeg()
    decoder.process(RawFrame(0, data, 1.0), now=0.0, wall=1.0)
    decoder.poll_offline(0.5)
    decoder.poll_offline(0.7)  # silent for more than 0.6 s
    decoder.process(RawFrame(0, data, 2.0), now=1.0, wall=2.0)
    assert [(s.camera, s.online) for s in drain(status)] == [(0, True), (0, False), (0, True)]


def test_corrupt_frame_is_dropped():
    decoder, frames, status = rig()
    decoder.process(RawFrame(0, b"not a jpeg", 1.0), now=0.0, wall=1.0)
    assert decoder.decode_errors == 1
    assert drain(frames) == []
    assert drain(status) == []


def test_unknown_camera_is_ignored():
    decoder, frames, status = rig()
    decoder.process(RawFrame(3, jpeg(), 1.0), now=0.0, wall=1.0)
    assert drain(frames) == drain(status) == []


class Collector:
    """Collects bus events so a test can wait for a specific one, in order."""

    def __init__(self, q):
        self._q = q
        self._items = []
        self._start = 0

    def wait(self, predicate, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self._items.extend(drain(self._q))
            for i in range(self._start, len(self._items)):
                if predicate(self._items[i]):
                    self._start = i + 1
                    return self._items[i]
            time.sleep(0.02)
        return None


def test_end_to_end_over_udp_with_camera_loss_and_recovery():
    bus = EventBus()
    frames = Collector(bus.subscribe(VideoFrame, maxsize=500))
    status = Collector(bus.subscribe(CameraStatus, maxsize=500))
    receiver, decoder = create_viewer_services(bus, {"video": VIDEO})
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    destination = ("127.0.0.1", receiver.port)
    cameras = [SyntheticCamera(0, 160, 120), SyntheticCamera(1, 160, 120)]
    workers = build_workers(
        {"video": VIDEO}, lambda i, device: cameras[i], lambda data: sock.sendto(data, destination)
    )
    services = [receiver, decoder, *workers]
    for service in services:
        service.start()
    try:
        assert status.wait(lambda s: s.camera == 0 and s.online)
        assert status.wait(lambda s: s.camera == 1 and s.online)
        assert frames.wait(lambda f: f.camera == 0)
        assert frames.wait(lambda f: f.camera == 1)

        cameras[1].available = False  # unplug camera 1
        assert status.wait(lambda s: s.camera == 1 and not s.online)
        assert frames.wait(lambda f: f.camera == 0)  # camera 0 keeps working

        cameras[1].available = True  # plug it back in
        assert status.wait(lambda s: s.camera == 1 and s.online)
        assert frames.wait(lambda f: f.camera == 1)
    finally:
        for worker in workers:
            worker.stop()
        receiver.stop()
        decoder.stop()
        for service in services:
            service.join(timeout=3)
        sock.close()