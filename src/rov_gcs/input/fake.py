import threading

from rov_gcs.input.devices import RawInput


class FakeGamepad:
    """Scriptable stand-in for a controller, for tests and hardware-free development."""

    def __init__(self, name="Fake Pad"):
        self.name = name
        self._lock = threading.Lock()
        self._connected = False
        self._pending = []
        self._axes = {}
        self._buttons = {}
        self._hats = {}

    def start(self):
        pass

    def stop(self):
        pass

    def plug_in(self):
        with self._lock:
            if not self._connected:
                self._connected = True
                self._pending.append((True, self.name))

    def unplug(self):
        with self._lock:
            if self._connected:
                self._connected = False
                self._axes, self._buttons, self._hats = {}, {}, {}
                self._pending.append((False, self.name))

    def set_axis(self, index, value):
        with self._lock:
            self._axes[index] = value

    def set_button(self, index, pressed):
        with self._lock:
            self._buttons[index] = int(pressed)

    def set_hat(self, index, value):
        with self._lock:
            self._hats[index] = value

    def poll_events(self):
        with self._lock:
            events, self._pending = self._pending, []
        return events

    def read(self):
        with self._lock:
            if not self._connected:
                return RawInput()
            return RawInput(dict(self._axes), dict(self._buttons), dict(self._hats))


class FakeKeyboard:
    def __init__(self):
        self._lock = threading.Lock()
        self._pressed = set()

    def start(self):
        pass

    def stop(self):
        pass

    def press(self, key):
        with self._lock:
            self._pressed.add(key)

    def release(self, key):
        with self._lock:
            self._pressed.discard(key)

    def snapshot(self):
        with self._lock:
            return set(self._pressed)