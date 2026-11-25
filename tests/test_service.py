import time

from rov_gcs.core.event_bus import EventBus
from rov_gcs.core.service import Service


class Ticker(Service):
    def __init__(self, bus):
        super().__init__("ticker", bus)
        self.count = 0

    def run(self):
        while not self.stopping:
            self.count += 1
            self.wait(0.01)


def test_service_runs_and_stops_promptly():
    svc = Ticker(EventBus())
    svc.start()
    time.sleep(0.1)
    started = time.monotonic()
    svc.stop()
    svc.join(timeout=2)
    assert not svc.is_alive()
    assert time.monotonic() - started < 0.5  # wait() wakes immediately, no long sleep
    assert svc.count > 0


def test_stop_before_start_exits_immediately():
    svc = Ticker(EventBus())
    svc.stop()
    svc.start()
    svc.join(timeout=1)
    assert not svc.is_alive()
    assert svc.count == 0


def test_service_is_a_daemon_thread():
    assert Ticker(EventBus()).daemon is True