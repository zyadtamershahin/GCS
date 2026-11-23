import os

import pytest

from rov_gcs.core.event_bus import EventBus
from rov_gcs.core.events import ProfileChanged
from rov_gcs.input.mapping import AxisMapping, Profile
from rov_gcs.input.profile_manager import ProfileManager


def write(folder, name, extra=""):
    (folder / f"{name}.yaml").write_text(f"name: {name}\n{extra}", encoding="utf-8")


@pytest.fixture
def setup(tmp_path):
    write(tmp_path, "default", "axes:\n  0: {name: yaw}\n")
    write(tmp_path, "xbox", 'match: ["Xbox 360"]\naxes:\n  0: {name: yaw}\n')
    bus = EventBus()
    return tmp_path, bus, ProfileManager(tmp_path, bus)


def test_starts_on_default_profile(setup):
    _, _, mgr = setup
    assert mgr.current.name == "default"
    assert mgr.names() == ["default", "xbox"]


def test_missing_default_raises(tmp_path):
    write(tmp_path, "xbox")
    with pytest.raises(ValueError):
        ProfileManager(tmp_path, EventBus())


def test_recognised_controller_loads_its_profile(setup):
    _, _, mgr = setup
    mgr.select_for_controller("Controller (XBOX 360 For Windows)")
    assert mgr.current.name == "xbox"


def test_unknown_controller_falls_back_to_default(setup):
    _, _, mgr = setup
    mgr.select_for_controller("Xbox 360")
    mgr.select_for_controller("Mystery Pad")
    assert mgr.current.name == "default"


def test_switch_publishes_event_only_when_profile_changes(setup):
    _, bus, mgr = setup
    q = bus.subscribe(ProfileChanged)
    mgr.select_for_controller("Xbox 360")
    mgr.select_for_controller("Xbox 360")
    assert q.get_nowait().name == "xbox"
    assert q.empty()


def test_select_unknown_name_raises(setup):
    _, _, mgr = setup
    with pytest.raises(KeyError):
        mgr.select("nope")


def test_invalid_file_is_skipped(setup):
    folder, _, _ = setup
    (folder / "broken.yaml").write_text("axes: [unclosed", encoding="utf-8")
    mgr = ProfileManager(folder, EventBus())
    assert mgr.names() == ["default", "xbox"]


def test_save_writes_file_and_loads_it(setup):
    folder, _, mgr = setup
    profile = Profile(
        name="custom",
        match=("Logitech",),
        axes={0: AxisMapping(name="roll", invert=True)},
        buttons={2: "lights"},
        keys={"w": ("axis", "surge", 1.0), "space": ("button", "lights", 1.0)},
    )
    path = mgr.save(profile)
    assert path == folder / "custom.yaml"
    assert "custom" in mgr.names()
    mgr.select("custom")
    assert mgr.current == profile  # full round trip through YAML


def test_save_rejects_unsafe_name(setup):
    _, _, mgr = setup
    with pytest.raises(ValueError):
        mgr.save(Profile(name="../evil"))


def test_check_for_changes_false_when_nothing_changed(setup):
    _, _, mgr = setup
    assert mgr.check_for_changes() is False


def test_edit_is_detected_and_applied_without_restart(setup):
    folder, bus, mgr = setup
    q = bus.subscribe(ProfileChanged)
    path = folder / "default.yaml"
    path.write_text("name: default\naxes:\n  0: {name: roll}\n", encoding="utf-8")
    stat = path.stat()  # force a new mtime so the test doesn't depend on clock resolution
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000))

    assert mgr.check_for_changes() is True
    assert mgr.current.axes[0].name == "roll"
    assert q.get_nowait().name == "default"


def test_new_file_is_picked_up(setup):
    folder, _, mgr = setup
    write(folder, "extra")
    assert mgr.check_for_changes() is True
    assert "extra" in mgr.names()
    