import argparse
import logging
import queue
import time
from rov_gcs.admin.client import AdminClient
from rov_gcs.admin.protocol import resolve_token
from rov_gcs.admin.service import AdminService
from rov_gcs.mnflty.client import MnfltyClient
from rov_gcs.mnflty.transport import TcpTransport
from rov_gcs.video.viewer import create_viewer_services

from rov_gcs.core.config import load_config
from rov_gcs.core.event_bus import EventBus
from rov_gcs.core.events import (
    Alert,
    CameraStatus,
    CommandResult,
    DeviceStatus,
    LinkStatus,
    MnfltyStatus,
    PayloadResult,
    ProfileChanged,
    Telemetry,
    VehicleState,
)
from rov_gcs.core.logging_setup import setup_logging
from rov_gcs.input.gamepad import GamepadReader
from rov_gcs.input.keyboard import KeyboardReader
from rov_gcs.input.profile_manager import ProfileManager
from rov_gcs.input.sampler import InputSampler
from rov_gcs.vehicle.pymavlink_link import PymavlinkLink
from rov_gcs.vehicle.service import MavlinkService

log = logging.getLogger("rov_gcs")


def drain(q):
    events = []
    while True:
        try:
            events.append(q.get_nowait())
        except queue.Empty:
            return events


def on_alert(e: Alert) -> None:
    if not e.active:
        log.info("ALERT CLEARED [%s]: %s", e.source, e.message)
    elif e.level == "critical":
        log.error("ALERT [%s]: %s", e.source, e.message)
    else:
        log.warning("ALERT [%s]: %s", e.source, e.message)


def main(argv=None):
    parser = argparse.ArgumentParser(description="ROV ground control station")
    parser.add_argument("--no-mnflty", action="store_true", help="do not connect to the bridge")
    parser.add_argument("--no-mavlink", action="store_true", help="run input only (Phase 1)")
    parser.add_argument("--no-video", action="store_true", help="do not receive camera streams")
    args = parser.parse_args(argv)

    cfg = load_config(args.config)
    setup_logging(cfg["logging"]["level"], cfg["logging"]["file"])

    bus = EventBus()
    inp = cfg["input"]
    profiles = ProfileManager(
        inp["profiles_dir"], bus, inp["default_profile"], inp["default_deadzone"]
    )

    # Operator-facing side: only listens to the bus (the GUI replaces this in Phase 4).
    latest_telemetry = {}
    handlers = {
        bus.subscribe(DeviceStatus): lambda e: log.warning(
            "Controller %s: %s", e.name, "CONNECTED" if e.connected else "DISCONNECTED"
        ),
        bus.subscribe(ProfileChanged): lambda e: log.info("Active profile: %s", e.name),
        bus.subscribe(LinkStatus): lambda e: log.warning(
            "Vehicle link: %s", "UP" if e.connected else "DOWN"
        ),
        bus.subscribe(VehicleState): lambda e: latest_telemetry.update(
            armed=e.armed, mode=e.mode
        ),
        bus.subscribe(Telemetry): lambda e: latest_telemetry.update(
            depth_m=e.depth_m, heading=e.heading_deg, battery_v=e.battery_v
        ),
        bus.subscribe(CommandResult): lambda e: log.info(
            "Command %s: %s (%s)", e.command, "OK" if e.ok else "FAILED", e.detail
        ),
        bus.subscribe(Alert): on_alert,
                bus.subscribe(AdminResult): lambda e: log.info(
            "Admin %s: %s (%s)", e.command, "OK" if e.ok else "FAILED", e.message
        ),
                bus.subscribe(MnfltyStatus): lambda e: log.warning(
            "MNFLTY link: %s (%s)", e.state.upper(), e.detail
        ),
        bus.subscribe(PayloadResult): lambda e: log.info(
            "Payload %s action %s: %s (%s)", e.payload, e.action, "OK" if e.ok else "FAILED", e.detail
        ),
                bus.subscribe(CameraStatus): lambda e: log.warning(
            "Camera %d: %s", e.camera, "ONLINE" if e.online else "OFFLINE"
        ),
    }

    services = [InputSampler(bus, cfg, GamepadReader(), KeyboardReader(), profiles)]
    if not args.no_mavlink:
        services.append(MavlinkService(bus, cfg, PymavlinkLink(cfg["mavlink"]["connection"])))
        admin = cfg["admin"]
    admin_client = AdminClient(
        admin["host"], int(admin["port"]), resolve_token(admin), float(admin["timeout_s"])
    )
    services.append(AdminService(bus, admin_client))
    if not args.no_mnflty:
        m = cfg["mnflty"]
        services.append(MnfltyClient(bus, cfg, TcpTransport(m["host"], int(m["port"]))))
    for service in services:
        service.start()
    log.info("Running. Press Ctrl+C to quit.")
    if not args.no_video:
        services.extend(create_viewer_services(bus, cfg))
    last_print = 0.0
    try:
        while True:
            for q, handle in handlers.items():
                for event in drain(q):
                    handle(event)
            now = time.monotonic()
            if latest_telemetry and now - last_print >= 2.0:
                last_print = now
                log.info("Vehicle: %s", latest_telemetry)
            time.sleep(0.05)
    except KeyboardInterrupt:
        log.info("Shutting down")
    finally:
        for service in services:
            service.stop()
        for service in services:
            service.join(timeout=2)


if __name__ == "__main__":
    main()