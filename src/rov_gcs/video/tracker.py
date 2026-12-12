import threading
from collections import deque


class CameraTracker:
    """Per-camera FPS, approximate latency and online/offline state. Pure logic."""

    def __init__(self, offline_after: float, fps_window: float, latency_window: float):
        self._offline_after = offline_after
        self._fps_window = fps_window
        self._latency_window = latency_window
        self._times = deque()
        self._deltas = deque()  # (arrival time, wall-clock delay of the frame)
        self._last = None
        self.online = False

    def frame(self, now: float, delta: float) -> bool:
        """Record a frame. Returns True if the camera just came (back) online."""
        came_online = not self.online
        self.online = True
        self._last = now
        self._times.append(now)
        self._deltas.append((now, delta))
        self._trim(now)
        return came_online

    def poll(self, now: float) -> bool:
        """Returns True if the camera just went offline (no frames for too long)."""
        if self.online and now - self._last > self._offline_after:
            self.online = False
            self._times.clear()
            self._deltas.clear()
            return True
        return False

    def fps(self, now: float) -> float:
        self._trim(now)
        if len(self._times) < 2:
            return 0.0
        span = self._times[-1] - self._times[0]
        return (len(self._times) - 1) / span if span > 0 else 0.0

    def latency_ms(self, now: float):
        """Delay above the best recently seen. The two machines' clocks may differ, so
        absolute latency is unknowable; this measures what queueing and jitter add."""
        self._trim(now)
        if not self._deltas:
            return None
        base = min(delta for _, delta in self._deltas)
        recent = [delta for _, delta in list(self._deltas)[-5:]]
        return max(0.0, (sum(recent) / len(recent) - base) * 1000.0)

    def _trim(self, now: float) -> None:
        while self._times and self._times[0] < now - self._fps_window:
            self._times.popleft()
        while self._deltas and self._deltas[0][0] < now - self._latency_window:
            self._deltas.popleft()


class LatestFrames:
    """One slot per camera: a newer frame overwrites an older one the decoder missed.

    This is where frames are dropped instead of queued up, so latency cannot build.
    """

    def __init__(self):
        self._items = {}
        self._cond = threading.Condition()
        self.dropped = 0

    def put(self, camera: int, item) -> None:
        with self._cond:
            if camera in self._items:
                self.dropped += 1
            self._items[camera] = item
            self._cond.notify()

    def take(self, timeout: float) -> list:
        with self._cond:
            if not self._items:
                self._cond.wait(timeout)
            items = list(self._items.values())
            self._items.clear()
            return items