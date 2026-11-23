import logging
import os

# Must be set before pygame is imported: no real window, and keep receiving
# controller events even when no window has focus (we are headless).
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

import pygame  # noqa: E402

from rov_gcs.input.devices import RawInput  # noqa: E402

log = logging.getLogger(__name__)


class GamepadReader:
    """pygame controller reader. Call every method from ONE thread (the sampler)."""

    def __init__(self):
        self._joy = None
        self._name = ""
        self._scanned = False

    def start(self):
        pygame.display.init()   # pygame's event system needs the (dummy) video system
        pygame.joystick.init()

    def stop(self):
        self._joy = None
        pygame.joystick.quit()
        pygame.display.quit()

    def _open(self, index):
        try:
            joy = pygame.joystick.Joystick(index)
        except pygame.error:
            log.exception("Could not open controller %s", index)
            return None
        self._joy = joy
        self._name = joy.get_name()
        log.info(
            "Controller connected: %s (%d axes, %d buttons, %d hats)",
            self._name, joy.get_numaxes(), joy.get_numbuttons(), joy.get_numhats(),
        )
        return (True, self._name)

    def _close(self):
        log.warning("Controller disconnected: %s", self._name)
        self._joy = None
        return (False, self._name)

    def poll_events(self):
        """Return a list of (connected, name) changes since the last call."""
        changes = []
        try:
            if not self._scanned:  # a controller that was already plugged in at startup
                self._scanned = True
                if self._joy is None and pygame.joystick.get_count() > 0:
                    changes.append(self._open(0))
            for event in pygame.event.get():
                if event.type == pygame.JOYDEVICEADDED and self._joy is None:
                    changes.append(self._open(event.device_index))
                elif (
                    event.type == pygame.JOYDEVICEREMOVED
                    and self._joy is not None
                    and event.instance_id == self._joy.get_instance_id()
                ):
                    changes.append(self._close())
        except pygame.error:
            log.exception("pygame event error")
        return [c for c in changes if c is not None]

    def read(self):
        if self._joy is None:
            return RawInput()
        try:
            joy = self._joy
            return RawInput(
                axes={i: joy.get_axis(i) for i in range(joy.get_numaxes())},
                buttons={i: joy.get_button(i) for i in range(joy.get_numbuttons())},
                hats={i: joy.get_hat(i) for i in range(joy.get_numhats())},
            )
        except pygame.error:
            log.warning("Lost controller while reading; waiting for events")
            return RawInput()