import queue
import threading
from collections import defaultdict


class EventBus:
    """Thread-safe publish/subscribe. Each subscriber gets its own queue."""

    def __init__(self):
        self._subscribers = defaultdict(list)
        self._lock = threading.Lock()

    def subscribe(self, event_type, maxsize=100):
        q = queue.Queue(maxsize=maxsize)
        with self._lock:
            self._subscribers[event_type].append(q)
        return q

    def publish(self, event):
        with self._lock:
            targets = list(self._subscribers[type(event)])
        for q in targets:
            try:
                q.put_nowait(event)
            except queue.Full:
                # Drop the oldest event so the newest always gets through.
                try:
                    q.get_nowait()
                except queue.Empty:
                    pass
                q.put_nowait(event)