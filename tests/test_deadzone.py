import pytest

from rov_gcs.input.deadzone import apply_deadzone


def test_inside_deadzone_is_zero():
    assert apply_deadzone(0.05, 0.10) == 0.0
    assert apply_deadzone(-0.05, 0.10) == 0.0


def test_exactly_at_edge_is_zero():
    assert apply_deadzone(0.10, 0.10) == 0.0


def test_full_deflection_is_one():
    assert apply_deadzone(1.0, 0.10) == pytest.approx(1.0)
    assert apply_deadzone(-1.0, 0.10) == pytest.approx(-1.0)


def test_output_is_smooth_just_outside_zone():
    assert 0.0 < apply_deadzone(0.11, 0.10) < 0.02


def test_sign_is_preserved():
    assert apply_deadzone(0.5, 0.10) > 0
    assert apply_deadzone(-0.5, 0.10) < 0


def test_midpoint_value():
    # (0.55 - 0.10) / 0.90 = 0.5
    assert apply_deadzone(0.55, 0.10) == pytest.approx(0.5)


def test_values_above_one_are_clamped():
    assert apply_deadzone(1.2, 0.10) == pytest.approx(1.0)


def test_zero_deadzone_passes_through():
    assert apply_deadzone(0.3, 0.0) == pytest.approx(0.3)


@pytest.mark.parametrize("bad", [-0.1, 1.0, 1.5])
def test_invalid_deadzone_raises(bad):
    with pytest.raises(ValueError):
        apply_deadzone(0.5, bad)