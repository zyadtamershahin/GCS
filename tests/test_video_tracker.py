import pytest

from rov_gcs.video.tracker import CameraTracker, LatestFrames


def make():
    return CameraTracker(offline_after=1.5, fps_window=2.0, latency_window=10.0)


def test_fps_is_measured_from_arrival_times():
    tracker = make()
    for i in range(21):
        tracker.frame(i * 0.05, 0.1)
    assert tracker.fps(1.0) == pytest.approx(20.0)


def test_fps_is_zero_with_fewer_than_two_frames():
    tracker = make()
    assert tracker.fps(0.0) == 0.0
    tracker.frame(0.0, 0.1)
    assert tracker.fps(0.0) == 0.0


def test_latency_is_the_delay_above_the_best_seen():
    tracker = make()
    for i in range(4):
        tracker.frame(i * 0.05, 0.10)
    assert tracker.latency_ms(0.2) == pytest.approx(0.0, abs=1e-6)
    tracker.frame(0.2, 0.30)
    assert tracker.latency_ms(0.2) == pytest.approx(40.0)  # mean of the last five minus the best


def test_latency_is_unknown_before_any_frame():
    assert make().latency_ms(0.0) is None


def test_offline_after_silence_and_back_online():
    tracker = make()
    assert tracker.frame(0.0, 0.1) is True  # first frame: came online
    assert tracker.poll(1.0) is False
    assert tracker.poll(1.6) is True  # silent for more than 1.5 s
    assert tracker.online is False
    assert tracker.poll(2.0) is False  # reported only once
    assert tracker.frame(2.1, 0.1) is True  # recovered
    assert tracker.frame(2.15, 0.1) is False


def test_a_camera_that_never_sent_anything_is_not_reported_offline():
    assert make().poll(100.0) is False


def test_stats_reset_when_a_camera_goes_offline():
    tracker = make()
    for i in range(5):
        tracker.frame(i * 0.05, 0.1)
    tracker.poll(5.0)
    assert tracker.fps(5.0) == 0.0
    assert tracker.latency_ms(5.0) is None


def test_mailbox_keeps_only_the_newest_frame_per_camera():
    mailbox = LatestFrames()
    for i in range(5):
        mailbox.put(0, f"old{i}" if i < 4 else "newest")
    mailbox.put(1, "other")
    assert sorted(mailbox.take(0.0)) == ["newest", "other"]
    assert mailbox.dropped == 4
    assert mailbox.take(0.01) == []