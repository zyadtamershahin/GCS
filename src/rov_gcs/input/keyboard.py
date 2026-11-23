import logging
import threading

log = logging.getLogger(__name__)


def key_name(key) -> str:
    """Normalise a pynput key to the names used in profiles: 'w', 'space', 'shift'."""
    char = getattr(key, "char", None)
    if char:
        return char.lower()
    name = getattr(key, "name", None)
    return name if name else str(key)


class KeyboardReader:
    """Tracks which keys are held, using pynput's listener thread (key down + key up)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._pressed = set()
        self._listener = None

    def start(self):
        from pynput import keyboard  # imported here so tests don't need a display

        self._listener = keyboard.Listener(on_press=self._down, on_release=self._up)
        self._listener.start()
        log.info("Keyboard listener started")

    def stop(self):
        if self._listener is not None:
            self._listener.stop()
            self._listener = None

    def _down(self, key):
        with self._lock:
            self._pressed.add(key_name(key))

    def _up(self, key):
        with self._lock:
            self._pressed.discard(key_name(key))

    def snapshot(self):
        with self._lock:
            return set(self._pressed)