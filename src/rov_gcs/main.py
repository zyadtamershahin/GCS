import logging
import queue
import time

from rov_gcs.core.config import load_config
from rov_gcs.core.event_bus import EventBus
from rov_gcs.core.events import DeviceStatus, InputState, ProfileChanged
from rov_gcs.core.logging_setup import setup_logging
from rov_gcs.input.gamepad import GamepadReader
from rov_gcs.input.keyboard import KeyboardReader
from rov_gcs.input.profile_manager import ProfileManager
from rov_gcs.input.sampler import InputSampler

log = logging.getLogger("rov_gcs")


def drain(q):
    events = []
    while True:
        try:
            events.append(q.get_nowait())
        except queue.Empty:
            return events


def main(config_path="config/settings.yaml"):
    cfg = load_config(config_path)
    setup_logging(cfg["logging"]["level"], cfg["logging"]["file"])

    bus = EventBus()
    inp = cfg["input"]
    profiles = ProfileManager(
        inp["profiles_dir"], bus, inp["default_profile"], inp["default_deadzone"]
    )

    # The operator-facing side only listens to the bus; it never touches the sampler.
    status_q = bus.subscribe(DeviceStatus)
    profile_q = bus.subscribe(ProfileChanged)
    state_q = bus.subscribe(InputState, maxsize=10)

    sampler = InputSampler(bus, cfg, GamepadReader(), KeyboardReader(), profiles)
    sampler.start()
    log.info("Running. Press Ctrl+C to quit.")

    last_print = 0.0
    try:
        while True:
            for e in drain(status_q):
                log.warning("Controller %s: %s", e.name, "CONNECTED" if e.connected else "DISCONNECTED")
            for e in drain(profile_q):
                log.info("Active profile: %s", e.name)
            states = drain(state_q)
            now = time.monotonic()
            if states and now - last_print >= 0.5:
                last_print = now
                log.info("Input: %s", {k: round(v, 2) for k, v in states[-1].axes.items()})
            time.sleep(0.05)
    except KeyboardInterrupt:
        log.info("Shutting down")
    finally:
        sampler.stop()
        sampler.join(timeout=2)


if __name__ == "__main__":
    main()
    