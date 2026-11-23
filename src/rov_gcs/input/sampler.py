import logging
import threading
import time

from rov_gcs.core.events import DeviceStatus, InputState

log = logging.getLogger(__name__)

PROFILE_CHECK_INTERVAL = 1.0  # seconds between checks for edited profile files


class InputSampler(threading.Thread):
    """Samples keyboard and gamepad at a fixed rate and publishes InputState events.

    Runs in its own thread and talks to the rest of the program only through the
    event bus, so the GUI, network and video code can never block it.
    """

    def __init__(self, bus, cfg, gamepad, keyboard, profiles):
        super().__init__(name="input-sampler", daemon=True)
        rate = float(cfg["input"]["sample_rate_hz"])
        if rate <= 0:
            raise ValueError(f"sample_rate_hz must be positive, got {rate}")
        self._period = 1.0 / rate
        self._bus = bus
        self._gamepad = gamepad
        self._keyboard = keyboard
        self._profiles = profiles
        self._stop_event = threading.Event()
        self._last_profile_check = 0.0
        self.ticks = 0

    def stop(self) -> None:
        self._stop_event.set()

    def tick(self) -> None:
        """One sampling cycle. Public so tests can drive it without a thread."""
        for connected, name in self._gamepad.poll_events():
            self._bus.publish(DeviceStatus(connected, name))
            if connected:
                self._profiles.select_for_controller(name)
            else:
                self._profiles.select_default()

        raw = self._gamepad.read()
        keys = self._keyboard.snapshot()
        axes, buttons = self._profiles.current.translate(raw.axes, raw.buttons, keys)
        self._bus.publish(InputState(axes, buttons, time.monotonic(), raw.hats))
        self.ticks += 1

        now = time.monotonic()
        if now - self._last_profile_check >= PROFILE_CHECK_INTERVAL:
            self._last_profile_check = now
            self._profiles.check_for_changes()

    def _start_device(self, device, label) -> None:
        try:
            device.start()
        except Exception:
            log.exception("Could not start %s; continuing without it", label)

    def run(self) -> None:
        # Devices are started inside this thread because pygame must be used
        # from the thread that initialised it.
        self._start_device(self._gamepad, "gamepad")
        self._start_device(self._keyboard, "keyboard")
        log.info("Input sampler running at %.0f Hz", 1.0 / self._period)
        next_t = time.monotonic()
        try:
            while not self._stop_event.is_set():
                try:
                    self.tick()
                except Exception:
                    log.exception("Input tick failed")  # never let the thread die

                next_t += self._period
                delay = next_t - time.monotonic()
                if delay > 0:
                    self._stop_event.wait(delay)
                elif -delay > 5 * self._period:
                    log.warning("Input sampler fell %.0f ms behind; resyncing", -delay * 1000)
                    next_t = time.monotonic()
                # else: slightly late, so skip waiting and catch up on the next tick
        finally:
            for device in (self._gamepad, self._keyboard):
                try:
                    device.stop()
                except Exception:
                    log.exception("Error stopping device")
            log.info("Input sampler stopped")