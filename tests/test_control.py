import pytest

from rov_gcs.vehicle.control import NEUTRAL, to_manual_control


def test_no_input_is_neutral():
    assert to_manual_control({}) == NEUTRAL


def test_full_surge_and_sway_and_yaw():
    assert to_manual_control({"surge": 1.0, "sway": -1.0, "yaw": 1.0}) == (1000, -1000, 500, 1000)


def test_heave_is_centred_on_500():
    assert to_manual_control({"heave": 1.0})[2] == 1000
    assert to_manual_control({"heave": -1.0})[2] == 0
    assert to_manual_control({"heave": 0.0})[2] == 500


def test_gain_limits_thrust():
    assert to_manual_control({"surge": 1.0, "heave": 1.0}, gain=0.5) == (500, 0, 750, 0)


def test_values_are_clamped():
    assert to_manual_control({"surge": 3.0, "heave": -3.0}) == (1000, 0, 0, 0)


@pytest.mark.parametrize("gain", [-1.0, 5.0])
def test_gain_is_clamped(gain):
    x, _, _, _ = to_manual_control({"surge": 1.0}, gain=gain)
    assert 0 <= x <= 1000