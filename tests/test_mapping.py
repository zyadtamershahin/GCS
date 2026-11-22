import pytest

from rov_gcs.input.mapping import Profile, load_profile

DATA = {
    "name": "test",
    "match": ["Xbox 360"],
    "axes": {
        0: {"name": "yaw", "deadzone": 0.10},
        1: {"name": "surge", "invert": True, "deadzone": 0.10},
    },
    "buttons": {0: "gripper_close"},
    "keyboard": {
        "w": {"axis": "surge", "value": 1.0},
        "space": "lights_toggle",
    },
}


def make():
    return Profile.from_dict(DATA)


def test_axis_is_renamed():
    axes, _ = make().translate({0: 0.5}, {})
    assert "yaw" in axes


def test_deadzone_is_applied():
    axes, _ = make().translate({0: 0.05}, {})
    assert axes["yaw"] == 0.0


def test_invert():
    axes, _ = make().translate({1: -1.0}, {})
    assert axes["surge"] == pytest.approx(1.0)


def test_missing_raw_axis_defaults_to_zero():
    axes, _ = make().translate({}, {})
    assert axes["yaw"] == 0.0


def test_button_mapping():
    _, buttons = make().translate({}, {0: 1})
    assert buttons["gripper_close"] is True


def test_keyboard_drives_axis():
    axes, _ = make().translate({}, {}, {"w"})
    assert axes["surge"] == pytest.approx(1.0)


def test_keyboard_button():
    _, buttons = make().translate({}, {}, {"space"})
    assert buttons["lights_toggle"] is True


def test_keyboard_and_stick_are_clamped():
    axes, _ = make().translate({1: -1.0}, {}, {"w"})   # stick gives +1, key adds +1
    assert axes["surge"] == pytest.approx(1.0)


def test_unknown_key_is_ignored():
    axes, _ = make().translate({}, {}, {"q"})
    assert axes["yaw"] == 0.0


def test_matches_controller_name_case_insensitive():
    assert make().matches("Controller (XBOX 360 For Windows)")
    assert not make().matches("PS4 Controller")


def test_missing_name_raises():
    with pytest.raises(ValueError):
        Profile.from_dict({"axes": {}})


def test_load_profile_from_file(tmp_path):
    f = tmp_path / "p.yaml"
    f.write_text("name: demo\naxes:\n  0: {name: yaw}\n", encoding="utf-8")
    profile = load_profile(f)
    assert profile.name == "demo"
    assert profile.axes[0].name == "yaw"