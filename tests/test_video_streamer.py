import pytest

from rov_gcs.video.protocol import Reassembler, parse_packet
from rov_gcs.video.sources import SyntheticCamera, encode_jpeg
from rov_gcs.video.streamer import CameraWorker, build_workers
from rov_gcs.video.viewer import decode_jpeg

SETTINGS = {"fps": 20, "jpeg_quality": 70, "chunk_bytes": 1200, "reopen_s": 2.0}


def make_worker(camera, sent, **kwargs):
    return CameraWorker(2, camera, sent.append, SETTINGS, session=9, wall=lambda: 100.0, **kwargs)


def test_synthetic_camera_produces_frames():
    camera = SyntheticCamera(0)
    assert camera.read() is None  # not opened yet
    camera.open()
    assert camera.read().shape == (240, 320, 3)


def test_unavailable_camera_cannot_be_opened():
    camera = SyntheticCamera(0)
    camera.available = False
    with pytest.raises(OSError):
        camera.open()


def test_jpeg_round_trip():
    camera = SyntheticCamera(0)
    camera.open()
    jpeg = encode_jpeg(camera.read(), 70)
    assert jpeg[:2] == b"\xff\xd8"
    assert decode_jpeg(jpeg).shape == (240, 320, 3)


def test_worker_sends_frames_that_reassemble_and_decode():
    sent = []
    worker = make_worker(SyntheticCamera(2), sent)
    assert worker.capture_once(0.0) is True
    packets = [parse_packet(d) for d in sent]
    assert {(p.camera, p.session, p.frame_id) for p in packets} == {(2, 9, 0)}
    reassembler = Reassembler()
    results = [r for p in packets if (r := reassembler.add(p)) is not None]
    capture_us, jpeg = results[0]
    assert capture_us == 100_000_000
    assert decode_jpeg(jpeg).shape == (240, 320, 3)
    sent.clear()
    worker.capture_once(0.05)
    assert parse_packet(sent[0]).frame_id == 1


def test_missing_camera_is_retried_after_a_delay():
    camera = SyntheticCamera(0)
    camera.available = False
    worker = make_worker(camera, [])
    assert worker.capture_once(0.0) is False
    camera.available = True
    assert worker.capture_once(1.0) is False  # next attempt is not due until 2.0
    assert worker.capture_once(2.1) is True


def test_camera_that_disappears_is_closed_and_reopened():
    camera = SyntheticCamera(0)
    worker = make_worker(camera, [])
    assert worker.capture_once(0.0) is True
    camera.available = False
    assert worker.capture_once(0.1) is False
    camera.available = True
    assert worker.capture_once(1.0) is False
    assert worker.capture_once(2.2) is True


def test_send_failure_does_not_raise_and_the_frame_number_is_kept():
    state = {"fail": True}
    sent = []

    def send(data):
        if state["fail"]:
            raise OSError("network unreachable")
        sent.append(data)

    worker = CameraWorker(0, SyntheticCamera(0), send, SETTINGS, session=1)
    assert worker.capture_once(0.0) is False
    assert worker.frames_sent == 0
    state["fail"] = False
    assert worker.capture_once(0.1) is True
    assert parse_packet(sent[0]).frame_id == 0


def test_build_workers_accepts_one_to_four_cameras():
    def build(devices):
        cfg = {"video": {**SETTINGS, "cameras": devices}}
        return build_workers(cfg, lambda i, device: SyntheticCamera(i), lambda data: None)

    assert len(build([0])) == 1
    assert len(build([0, 1, 2, 3])) == 4
    for bad in ([], [0, 1, 2, 3, 4]):
        with pytest.raises(ValueError):
            build(bad)


def test_fps_must_be_positive():
    with pytest.raises(ValueError):
        CameraWorker(0, SyntheticCamera(0), lambda d: None, {**SETTINGS, "fps": 0}, session=1)