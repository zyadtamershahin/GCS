import threading


class Service(threading.Thread):
    """Base class for a long-running component with its own thread.

    Subclasses implement run() and loop until self.stopping is True. They talk to
    the rest of the program only through the event bus.
    """

    def __init__(self, name: str, bus):
        super().__init__(name=name, daemon=True)
        self.bus = bus
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    @property
    def stopping(self) -> bool:
        return self._stop_event.is_set()

    def wait(self, seconds: float) -> bool:
        """Sleep that wakes immediately on stop(). Returns True if stop was requested."""
        return self._stop_event.wait(seconds)