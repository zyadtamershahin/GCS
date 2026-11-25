import pytest

from rov_gcs.vehicle.failsafe import INPUT_LOST, LINK_LOST, OK, FailsafeMonitor


def make():
    return FailsafeMonitor(input_timeout=0.5, heartbeat_timeout=3.0)


def test_healthy_is_ok():
    state, changed = make().update(10.0, last_input=9.9, last_heartbeat=9.0)
    assert state == OK
    assert changed is False


def test_no_heartbeat_yet_is_link_lost():
    state, changed = make().update(10.0, last_input=9.9, last_heartbeat=None)
    assert (state, changed) == (LINK_LOST, True)


def test_stale_heartbeat_is_link_lost():
    assert make().update(10.0, 9.9, 6.0)[0] == LINK_LOST


def test_stale_input_is_input_lost():
    assert make().update(10.0, 9.0, 9.5)[0] == INPUT_LOST


def test_link_lost_takes_priority():
    assert make().update(10.0, 1.0, 1.0)[0] == LINK_LOST


def test_change_reported_once_then_recovery():
    fs = make()
    assert fs.update(10.0, 9.0, 9.5) == (INPUT_LOST, True)
    assert fs.update(10.1, 9.0, 9.6) == (INPUT_LOST, False)
    assert fs.neutral_required is True
    assert fs.update(10.2, 10.1, 10.0) == (OK, True)
    assert fs.neutral_required is False


def test_timeouts_must_be_positive():
    with pytest.raises(ValueError):
        FailsafeMonitor(0, 3.0)