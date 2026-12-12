import pytest

from rov_gcs.mnflty.protocol import (
    Action,
    ErrorCode,
    Frame,
    MsgType,
    Payload,
    Status,
    command,
    error_frame,
    ping,
    pong,
    reply,
)
from rov_gcs.mnflty.simulator import SimulatedDevice


def test_ping_gets_a_pong_with_the_same_seq():
    assert SimulatedDevice().handle(ping(42), 0.0) == [pong(42)]


def test_gripper_command_is_applied_and_acknowledged():
    device = SimulatedDevice()
    out = device.handle(command(1, Payload.GRIPPER_A, Action.CLOSE, 50), 0.0)
    assert out == [reply(1, Payload.GRIPPER_A, Action.CLOSE, Status.OK)]
    assert device.action[Payload.GRIPPER_A] == Action.CLOSE
    assert device.power[Payload.GRIPPER_A] == 50


def test_stop_clears_the_power():
    device = SimulatedDevice()
    device.handle(command(1, Payload.PUMP_A, Action.PUMP_ON, 80), 0.0)
    device.handle(command(2, Payload.PUMP_A, Action.STOP), 0.1)
    assert device.power[Payload.PUMP_A] == 0
    assert not device.active()


@pytest.mark.parametrize(
    ("payload", "action", "param", "status"),
    [
        (9, Action.STOP, 0, Status.UNKNOWN_PAYLOAD),
        (Payload.PUMP_A, Action.OPEN, 50, Status.UNKNOWN_ACTION),
        (Payload.PUMP_A, Action.PUMP_ON, 101, Status.BAD_PARAM),
    ],
)
def test_invalid_commands_are_refused_and_change_nothing(payload, action, param, status):
    device = SimulatedDevice()
    out = device.handle(command(3, payload, action, param), 0.0)
    assert out == [reply(3, payload, action, status)]
    assert not device.active()


def test_malformed_command_gets_an_error_frame():
    out = SimulatedDevice().handle(Frame(MsgType.COMMAND, 7, b"\x01"), 0.0)
    assert out == [error_frame(7, ErrorCode.BAD_LENGTH)]


def test_unknown_message_type_gets_an_error_frame():
    out = SimulatedDevice().handle(Frame(0x55, 8), 0.0)
    assert out == [error_frame(8, ErrorCode.UNKNOWN_TYPE)]


def test_watchdog_stops_everything_when_frames_stop_arriving():
    device = SimulatedDevice(watchdog_s=2.0)
    device.handle(command(1, Payload.PUMP_A, Action.PUMP_ON, 80), 0.0)
    assert device.tick(1.5) is False
    assert device.active()
    assert device.tick(2.5) is True
    assert not device.active()
    assert device.tick(3.0) is False  # already stopped


def test_pings_keep_the_watchdog_quiet():
    device = SimulatedDevice(watchdog_s=2.0)
    device.handle(command(1, Payload.PUMP_A, Action.PUMP_ON, 80), 0.0)
    device.handle(ping(2), 1.5)
    assert device.tick(3.0) is False
    assert device.active()