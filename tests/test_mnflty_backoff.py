import pytest

from rov_gcs.mnflty.backoff import Backoff


def test_delays_double_up_to_the_maximum():
    backoff = Backoff(0.5, 8.0)
    assert [backoff.next_delay() for _ in range(7)] == [0.5, 1.0, 2.0, 4.0, 8.0, 8.0, 8.0]


def test_reset_starts_again_from_the_initial_delay():
    backoff = Backoff(0.5, 8.0)
    backoff.next_delay()
    backoff.next_delay()
    backoff.reset()
    assert backoff.next_delay() == 0.5


@pytest.mark.parametrize("args", [(0, 1), (-1, 1), (2, 1), (1, 2, 0.5)])
def test_invalid_settings_are_rejected(args):
    with pytest.raises(ValueError):
        Backoff(*args)