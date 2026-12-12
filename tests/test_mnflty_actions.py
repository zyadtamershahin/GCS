from rov_gcs.core.events import PayloadRequest
from rov_gcs.mnflty.actions import PayloadButtons
from rov_gcs.mnflty.protocol import Action, Payload


def test_press_runs_the_payload_once_and_release_stops_it():
    buttons = PayloadButtons()
    assert buttons.process({"pump_a": True}) == [PayloadRequest(Payload.PUMP_A, Action.PUMP_ON)]
    assert buttons.process({"pump_a": True}) == []
    assert buttons.process({}) == [PayloadRequest(Payload.PUMP_A, Action.STOP)]
    assert buttons.process({}) == []


def test_switching_direction_without_releasing_sends_one_request():
    buttons = PayloadButtons()
    buttons.process({"gripper_a_open": True})
    out = buttons.process({"gripper_a_open": False, "gripper_a_close": True})
    assert out == [PayloadRequest(Payload.GRIPPER_A, Action.CLOSE)]


def test_payloads_are_independent():
    buttons = PayloadButtons()
    out = buttons.process({"gripper_b_open": True, "pump_b": True})
    assert set(out) == {
        PayloadRequest(Payload.GRIPPER_B, Action.OPEN),
        PayloadRequest(Payload.PUMP_B, Action.PUMP_ON),
    }


def test_nothing_pressed_means_no_requests():
    assert PayloadButtons().process({}) == []