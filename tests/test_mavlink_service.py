import time
from types import SimpleNamespace

import pytest

from rov_gcs.core.event_bus import EventBus
from rov_gcs.core.events import (
    Alert,
    ArmRequest,
    CommandResult,
    DeviceStatus,
    InputState,
    LinkStatus,
    ModeRequest,
    Telemetry,
    VehicleState,
)
from rov_gcs.vehicle.control import NEUTRAL
from rov_gcs.vehicle.fake import FakeVehicle
from rov_gcs.vehicle.messages import CMD_ARM_DISARM, AckMsg, HeartbeatMsg, TelemetryMsg
from rov_gcs.vehicle.service import MavlinkService

CFG = {
    "mavlink": {
        "send_rate_hz": 20,
        "gain": 1.0,
        "heartbeat_timeout_s": 3.0,
        "input_timeout_s": 0.5,
        "command_timeout_s": 2.0,
        "command_retries": 3,
    }
}


def drain(q):
    items = []
    while not q.empty():
        items.append(q.get_nowait())
    return items


@pytest.fixture
def rig():
    bus = EventBus()
    link = FakeVehicle()
    return SimpleNamespace(
        bus=bus,
        link=link,
        svc=MavlinkService(bus, CFG, link),
        link_q=bus.subscribe(LinkStatus),
        state_q=bus.subscribe(VehicleState),
        tele_q=bus.subscribe(Telemetry),
        result_q=bus.subscribe(CommandResult),
        alert_q=bus.subscribe(Alert),
    )


def feed(rig, t, axes=None, buttons=None, heartbeat=True):
    """One simulated moment: a heartbeat, fresh operator input, then a service step."""
    if heartbeat:
        rig.svc.handle_message(HeartbeatMsg(1, False, "MANUAL"), t)
    rig.bus.publish(InputState(axes or {}, buttons or {}, t))
    rig.svc.step(t)


def pump(rig, t):
    """Deliver everything the fake vehicle has queued."""
    msg = rig.link.recv(0)
    while msg is not None:
        rig.svc.handle_message(msg, t)
        msg = rig.link.recv(0)


# ---- link and heartbeat (R20) -------------------------------------------
def test_link_status_and_vehicle_state_published(rig):
    rig.svc.step(0.0)
    assert drain(rig.link_q) == [LinkStatus(False, 0.0, 0)]
    feed(rig, 0.1)
    assert drain(rig.link_q) == [LinkStatus(True, 0.1, 1)]
    assert drain(rig.state_q)[-1] == VehicleState(False, "MANUAL", 0.1)


def test_no_link_alert_is_raised_then_cleared(rig):
    rig.svc.step(0.0)
    assert [(a.source, a.active) for a in drain(rig.alert_q)] == [("failsafe", True)]
    feed(rig, 0.1)
    assert [(a.source, a.active) for a in drain(rig.alert_q)] == [("failsafe", False)]


# ---- steady control (R22) -----------------------------------------------
def test_control_is_sent_at_the_configured_rate(rig):
    for i in range(200):  # 1 simulated second in 5 ms steps
        feed(rig, i * 0.005, {"surge": 0.5})
    assert 19 <= len(rig.link.sent_controls) <= 21
    assert rig.link.sent_controls[-1] == (500, 0, 500, 0)


def test_gcs_heartbeat_is_sent_about_once_per_second(rig):
    for i in range(300):
        feed(rig, i * 0.01)
    assert 2 <= rig.link.heartbeats_sent <= 4


# ---- failsafe (R24) -----------------------------------------------------
def test_input_loss_sends_neutral_and_alerts(rig):
    feed(rig, 0.0, {"surge": 1.0})
    assert rig.link.sent_controls[-1] == (1000, 0, 500, 0)
    drain(rig.alert_q)
    rig.svc.handle_message(HeartbeatMsg(1, False, "MANUAL"), 1.0)
    rig.svc.step(1.0)  # no input for 1 s; the limit is 0.5 s
    assert rig.link.sent_controls[-1] == NEUTRAL
    alerts = drain(rig.alert_q)
    assert alerts[-1].active and alerts[-1].level == "critical"


def test_link_loss_sends_neutral_and_alerts(rig):
    feed(rig, 0.0, {"surge": 1.0})
    drain(rig.alert_q)
    drain(rig.link_q)
    feed(rig, 5.0, {"surge": 1.0}, heartbeat=False)  # heartbeat 5 s old; limit is 3 s
    assert rig.link.sent_controls[-1] == NEUTRAL
    assert drain(rig.link_q)[-1].connected is False
    assert drain(rig.alert_q)[-1].active is True


def test_control_and_streams_resume_after_link_recovers(rig):
    feed(rig, 0.0, {"surge": 1.0})
    feed(rig, 5.0, {"surge": 1.0}, heartbeat=False)
    feed(rig, 5.1, {"surge": 1.0})
    assert rig.link.sent_controls[-1] == (1000, 0, 500, 0)
    assert rig.link.streams_requested == 2


def test_controller_disconnect_raises_and_clears_alert(rig):
    feed(rig, 0.0)
    drain(rig.alert_q)
    rig.bus.publish(DeviceStatus(False, "pad"))
    feed(rig, 0.1)
    assert [(a.source, a.active) for a in drain(rig.alert_q)] == [("input", True)]
    rig.bus.publish(DeviceStatus(True, "pad"))
    feed(rig, 0.2)
    assert [(a.source, a.active) for a in drain(rig.alert_q)] == [("input", False)]


# ---- arm / disarm / mode (R21) ------------------------------------------
def test_arm_confirmed_by_ack(rig):
    feed(rig, 0.0)
    rig.bus.publish(ArmRequest(True))
    rig.svc.step(0.1)
    assert rig.link.sent_arm == [True]
    pump(rig, 0.1)
    assert drain(rig.result_q)[-1] == CommandResult("arm", True, "COMMAND_ACK accepted")
    assert drain(rig.state_q)[-1].armed is True


def test_arm_confirmed_by_heartbeat_alone(rig):
    rig.link.auto_respond = False
    feed(rig, 0.0)
    rig.bus.publish(ArmRequest(True))
    rig.svc.step(0.1)
    rig.svc.handle_message(HeartbeatMsg(1, True, "MANUAL"), 0.2)
    assert drain(rig.result_q)[-1] == CommandResult("arm", True, "heartbeat confirms armed")


def test_arm_rejected_by_vehicle(rig):
    rig.link.auto_respond = False
    feed(rig, 0.0)
    rig.bus.publish(ArmRequest(True))
    rig.svc.step(0.1)
    rig.svc.handle_message(AckMsg(CMD_ARM_DISARM, False, 4), 0.2)
    result = drain(rig.result_q)[-1]
    assert not result.ok
    assert "rejected" in result.detail


def test_unanswered_arm_is_retried_then_fails(rig):
    rig.link.auto_respond = False
    feed(rig, 0.0)
    rig.bus.publish(ArmRequest(True))
    for t in (0.1, 2.2, 4.3):
        feed(rig, t)
    assert rig.link.sent_arm == [True, True, True]
    assert drain(rig.result_q) == []
    feed(rig, 6.4)
    result = drain(rig.result_q)[-1]
    assert not result.ok
    assert "no response" in result.detail


def test_mode_change_confirmed_by_heartbeat(rig):
    feed(rig, 0.0)
    rig.bus.publish(ModeRequest("alt_hold"))
    rig.svc.step(0.1)
    assert rig.link.sent_modes == ["ALT_HOLD"]
    pump(rig, 0.1)
    assert drain(rig.result_q)[-1] == CommandResult(
        "mode:ALT_HOLD", True, "heartbeat confirms mode ALT_HOLD"
    )


def test_unknown_mode_fails_immediately(rig):
    feed(rig, 0.0)
    rig.bus.publish(ModeRequest("WARP"))
    rig.svc.step(0.1)
    result = drain(rig.result_q)[-1]
    assert not result.ok
    assert rig.link.sent_modes == []


def test_arm_refused_without_link(rig):
    rig.bus.publish(ArmRequest(True))
    rig.svc.step(0.1)
    assert rig.link.sent_arm == []
    assert drain(rig.result_q)[-1].detail == "no vehicle link"


def test_arm_refused_during_failsafe_but_disarm_allowed(rig):
    rig.svc.handle_message(HeartbeatMsg(1, False, "MANUAL"), 0.0)
    rig.bus.publish(ArmRequest(True))
    rig.svc.step(0.1)  # link is fine but no operator input has ever arrived
    assert rig.link.sent_arm == []
    assert "failsafe" in drain(rig.result_q)[-1].detail
    rig.bus.publish(ArmRequest(False))
    rig.svc.step(0.2)
    assert rig.link.sent_arm == [False]


def test_button_press_requests_arm_only_once(rig):
    feed(rig, 0.0)
    feed(rig, 0.1, buttons={"arm": True})
    feed(rig, 0.2, buttons={"arm": True})
    assert rig.link.sent_arm == [True]


# ---- telemetry (R23) ----------------------------------------------------
def test_telemetry_is_merged_and_published(rig):
    rig.svc.handle_message(TelemetryMsg(depth_m=1.5), 1.0)
    rig.svc.handle_message(TelemetryMsg(battery_v=15.8), 1.1)
    first, second = drain(rig.tele_q)
    assert (first.depth_m, first.battery_v) == (1.5, None)
    assert (second.depth_m, second.battery_v) == (1.5, 15.8)


# ---- the real thread ----------------------------------------------------
def keep_alive_until(rig, condition, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        rig.link.push(HeartbeatMsg(1, rig.link.armed, rig.link.mode))
        rig.bus.publish(InputState({"surge": 0.5}, {}, time.monotonic()))
        if condition():
            return True
        time.sleep(0.01)
    return False


def test_service_thread_end_to_end(rig):
    results = []

    def armed_result():
        results.extend(drain(rig.result_q))
        return any(r.ok and r.command == "arm" for r in results)

    rig.svc.start()
    try:
        assert keep_alive_until(rig, lambda: len(rig.link.sent_controls) >= 5)
        rig.bus.publish(ArmRequest(True))
        assert keep_alive_until(rig, armed_result)
    finally:
        rig.svc.stop()
        rig.svc.join(timeout=2)
    assert not rig.svc.is_alive()
    assert rig.link.sent_controls[-1] == NEUTRAL  # neutral is sent on shutdown


def test_send_rate_must_be_positive(rig):
    bad = {"mavlink": {**CFG["mavlink"], "send_rate_hz": 0}}
    with pytest.raises(ValueError):
        MavlinkService(rig.bus, bad, rig.link)