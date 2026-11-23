import time
from types import SimpleNamespace

import pytest

from rov_gcs.core.event_bus import EventBus
from rov_gcs.core.events import DeviceStatus, InputState
from rov_gcs.input.fake import FakeGamepad, FakeKeyboard
from rov_gcs.input.profile_manager import ProfileManager
from rov_gcs.input.sampler import InputSampler

CFG = {"input": {"sample_rate_hz": 50}}
DEFAULT = "name: default\naxes:\n  0: {name: yaw}\nkeyboard:\n  w: {axis: surge, value: 1.0}\n"
XBOX = 'name: xbox\nmatch: ["Xbox"]\naxes:\n  0: {name: roll}\n'


def drain(q):
    items = []
    while not q.empty():
        items.append(q.get_nowait())
    return items


class FlakyPad(FakeGamepad):
    """Raises on the first few reads, like a controller glitching."""

    def __init__(self):
        super().__init__("Xbox 360 Pad")
        self.calls = 0

    def read(self):
        self.calls += 1
        if self.calls <= 3:
            raise RuntimeError("boom")
        return super().read()


@pytest.fixture
def rig(tmp_path):
    (tmp_path / "default.yaml").write_text(DEFAULT, encoding="utf-8")
    (tmp_path / "xbox.yaml").write_text(XBOX, encoding="utf-8")
    bus = EventBus()
    pad = FakeGamepad("Xbox 360 Pad")
    kb = FakeKeyboard()
    profiles = ProfileManager(tmp_path, bus)
    return SimpleNamespace(
        bus=bus,
        pad=pad,
        kb=kb,
        profiles=profiles,
        states=bus.subscribe(InputState, maxsize=1000),
        status=bus.subscribe(DeviceStatus),
        sampler=InputSampler(bus, CFG, pad, kb, profiles),
    )


def test_keyboard_only_still_publishes_state(rig):
    rig.kb.press("w")
    rig.sampler.tick()
    state = rig.states.get_nowait()
    assert state.axes["surge"] == pytest.approx(1.0)
    assert state.axes["yaw"] == 0.0


def test_plug_in_publishes_status_and_selects_profile(rig):
    rig.pad.plug_in()
    rig.sampler.tick()
    assert rig.status.get_nowait() == DeviceStatus(True, "Xbox 360 Pad")
    assert rig.profiles.current.name == "xbox"

    rig.pad.set_axis(0, 1.0)
    rig.sampler.tick()
    assert drain(rig.states)[-1].axes["roll"] == pytest.approx(1.0)


def test_unplug_reports_falls_back_and_outputs_zeros(rig):
    rig.pad.plug_in()
    rig.pad.set_axis(0, 1.0)
    rig.sampler.tick()
    rig.pad.unplug()
    rig.sampler.tick()

    assert [s.connected for s in drain(rig.status)] == [True, False]
    assert rig.profiles.current.name == "default"
    last = drain(rig.states)[-1]
    assert last.axes["yaw"] == 0.0
    assert "roll" not in last.axes


def test_reconnect_reselects_profile(rig):
    rig.pad.plug_in()
    rig.sampler.tick()
    rig.pad.unplug()
    rig.sampler.tick()
    rig.pad.plug_in()
    rig.sampler.tick()
    assert rig.profiles.current.name == "xbox"


def test_hats_are_forwarded(rig):
    rig.pad.plug_in()
    rig.pad.set_hat(0, (1, 0))
    rig.sampler.tick()
    assert drain(rig.states)[-1].hats == {0: (1, 0)}


def test_rate_must_be_positive(rig):
    with pytest.raises(ValueError):
        InputSampler(rig.bus, {"input": {"sample_rate_hz": 0}}, rig.pad, rig.kb, rig.profiles)


def test_thread_samples_near_configured_rate(rig):
    rig.sampler.start()
    time.sleep(1.0)
    rig.sampler.stop()
    rig.sampler.join(timeout=2)
    assert not rig.sampler.is_alive()
    count = len(drain(rig.states))
    assert 35 <= count <= 65  # about 50, with room for slow CI machines


def test_thread_survives_device_errors(rig):
    flaky = FlakyPad()
    sampler = InputSampler(rig.bus, CFG, flaky, rig.kb, rig.profiles)
    sampler.start()
    time.sleep(0.3)
    sampler.stop()
    sampler.join(timeout=2)
    assert flaky.calls > 3
    assert sampler.ticks > 0