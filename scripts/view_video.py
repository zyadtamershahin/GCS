"""Show the camera streams in simple windows. Press q to quit."""
import queue

import cv2

from rov_gcs.core.config import load_config
from rov_gcs.core.event_bus import EventBus
from rov_gcs.core.events import CameraStatus, VideoFrame
from rov_gcs.core.logging_setup import setup_logging
from rov_gcs.video.viewer import create_viewer_services


def main():
    cfg = load_config()
    setup_logging(cfg["logging"]["level"], cfg["logging"]["file"])
    bus = EventBus()
    frames = bus.subscribe(VideoFrame, maxsize=8)
    status = bus.subscribe(CameraStatus)
    services = create_viewer_services(bus, cfg)
    for service in services:
        service.start()
    try:
        while True:
            try:
                event = frames.get(timeout=0.05)
                cv2.imshow(f"camera {event.camera}", event.image)
            except queue.Empty:
                pass
            while not status.empty():
                s = status.get_nowait()
                print(f"camera {s.camera}: {'ONLINE' if s.online else 'OFFLINE'}")  # noqa: T201
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
    finally:
        for service in services:
            service.stop()
        for service in services:
            service.join(timeout=2)
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()