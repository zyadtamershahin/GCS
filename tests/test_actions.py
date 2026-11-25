from rov_gcs.core.events import ArmRequest, ModeRequest
from rov_gcs.vehicle.actions import ActionTranslator


def test_press_fires_once_not_every_sample():
    t = ActionTranslator()
    assert t.process({"arm": True}) == [ArmRequest(True)]
    assert t.process({"arm": True}) == []
    assert t.process({"arm": True}) == []


def test_release_and_press_again_fires_again():
    t = ActionTranslator()
    t.process({"arm": True})
    t.process({})
    assert t.process({"arm": True}) == [ArmRequest(True)]


def test_disarm_and_mode_buttons():
    t = ActionTranslator()
    assert t.process({"disarm": True}) == [ArmRequest(False)]
    assert t.process({"mode_depth_hold": True}) == [ModeRequest("ALT_HOLD")]


def test_button_held_at_startup_still_fires_once():
    # Held before we started watching: treated as a fresh press. Safe, because the
    # service only acts on it after a confirmed link (Part 2).
    assert ActionTranslator().process({"arm": True}) == [ArmRequest(True)]


def test_unknown_buttons_ignored():
    assert ActionTranslator().process({"lights": True}) == []