import queue
import threading

from rov_gcs.core.event_bus import EventBus
from rov_gcs.core.events import DeviceStatus, InputState


def test_event_reaches_all_subscribers():
    bus = EventBus()
    q1 = bus.subscribe(DeviceStatus)
    q2 = bus.subscribe(DeviceStatus)
    event = DeviceStatus(True, "pad")
    bus.publish(event)
    assert q1.get_nowait() is event
    assert q2.get_nowait() is event


def test_subscribers_only_get_their_event_type():
    bus = EventBus()
    q = bus.subscribe(InputState)
    bus.publish(DeviceStatus(True, "pad"))
    assert q.empty()


def test_full_queue_drops_oldest():
    bus = EventBus()
    q = bus.subscribe(DeviceStatus, maxsize=2)
    for i in range(4):
        bus.publish(DeviceStatus(True, f"pad{i}"))
    names = [q.get_nowait().name, q.get_nowait().name]
    assert names == ["pad2", "pad3"]
    assert q.empty()


def test_publish_from_another_thread():
    bus = EventBus()
    q = bus.subscribe(DeviceStatus)
    t = threading.Thread(target=lambda: bus.publish(DeviceStatus(False, "pad")))
    t.start()
    t.join()
    assert q.get(timeout=1).connected is False


def test_publish_with_no_subscribers_is_fine():
    EventBus().publish(DeviceStatus(True, "pad"))


def test_empty_queue_raises_empty():
    bus = EventBus()
    q = bus.subscribe(DeviceStatus)
    try:
        q.get_nowait()
    except queue.Empty:
        return
    raise AssertionError("expected queue.Empty")