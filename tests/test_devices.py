from types import SimpleNamespace

from rov_gcs.input.fake import FakeGamepad, FakeKeyboard
from rov_gcs.input.keyboard import key_name


def test_plug_in_is_reported_once():
    pad = FakeGamepad("Pad A")
    pad.plug_in()
    assert pad.poll_events() == [(True, "Pad A")]
    assert pad.poll_events() == []


def test_unplug_reports_and_clears_state():
    pad = FakeGamepad()
    pad.plug_in()
    pad.set_axis(0, 0.7)
    pad.poll_events()
    pad.unplug()
    assert pad.poll_events() == [(False, "Fake Pad")]
    assert pad.read().axes == {}


def test_read_while_unplugged_is_empty_not_an_error():
    assert FakeGamepad().read().axes == {}


def test_reconnect_after_unplug():
    pad = FakeGamepad()
    pad.plug_in()
    pad.unplug()
    pad.plug_in()
    assert [c for c, _ in pad.poll_events()] == [True, False, True]


def test_axes_buttons_and_hats_are_read():
    pad = FakeGamepad()
    pad.plug_in()
    pad.set_axis(1, -0.5)
    pad.set_button(0, True)
    pad.set_hat(0, (1, 0))
    raw = pad.read()
    assert raw.axes == {1: -0.5}
    assert raw.buttons == {0: 1}
    assert raw.hats == {0: (1, 0)}


def test_keyboard_key_down_and_up():
    kb = FakeKeyboard()
    kb.press("w")
    kb.press("a")
    kb.release("w")
    assert kb.snapshot() == {"a"}


def test_key_name_for_characters_and_special_keys():
    assert key_name(SimpleNamespace(char="W")) == "w"
    assert key_name(SimpleNamespace(char=None, name="space")) == "space"
    assert key_name("odd") == "odd"