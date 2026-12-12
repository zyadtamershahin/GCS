import pytest

from rov_gcs.mnflty.protocol import (
    MAX_PAYLOAD,
    SOF,
    Action,
    ErrorCode,
    Frame,
    FrameDecoder,
    MsgType,
    Payload,
    Status,
    command,
    crc16,
    encode,
    error_frame,
    ping,
    reply,
    parse_command,
    parse_reply,
    validate_command,
)


def test_crc16_known_vector():
    assert crc16(b"123456789") == 0x29B1


def test_encode_layout():
    data = encode(ping(7))
    assert data[0] == SOF
    assert data[1] == 2  # LEN = TYPE + SEQ
    assert data[2] == MsgType.PING
    assert data[3] == 7
    assert len(data) == 6
    assert int.from_bytes(data[4:6], "big") == crc16(data[1:4])


def test_command_payload_layout():
    data = encode(command(1, Payload.PUMP_A, Action.PUMP_ON, 60))
    assert data[1] == 5  # TYPE + SEQ + 3 payload bytes
    assert data[4:7] == bytes([3, 3, 60])


def test_round_trip_for_every_frame_kind():
    frames = [
        ping(0),
        command(255, Payload.GRIPPER_B, Action.CLOSE, 40),
        reply(9, Payload.PUMP_B, Action.STOP, Status.OK),
        error_frame(3, ErrorCode.BAD_CRC),
    ]
    for frame in frames:
        assert FrameDecoder().feed(encode(frame)) == [frame]


@pytest.mark.parametrize("seq", [-1, 256])
def test_bad_seq_is_rejected(seq):
    with pytest.raises(ValueError):
        encode(Frame(MsgType.PING, seq))


def test_oversized_payload_is_rejected():
    with pytest.raises(ValueError):
        encode(Frame(MsgType.COMMAND, 1, bytes(MAX_PAYLOAD + 1)))


def test_parse_helpers():
    assert parse_command(command(1, 2, 1, 50)) == (2, 1, 50)
    assert parse_reply(reply(1, 3, 3, 0)) == (3, 3, 0)
    with pytest.raises(ValueError):
        parse_command(ping(1))
    with pytest.raises(ValueError):
        parse_command(Frame(MsgType.COMMAND, 1, b"\x01"))


@pytest.mark.parametrize(
    ("payload", "action", "param", "expected"),
    [
        (Payload.GRIPPER_A, Action.OPEN, 100, Status.OK),
        (Payload.GRIPPER_B, Action.CLOSE, 0, Status.OK),
        (Payload.PUMP_A, Action.PUMP_ON, 50, Status.OK),
        (Payload.PUMP_B, Action.STOP, 0, Status.OK),
        (9, Action.STOP, 0, Status.UNKNOWN_PAYLOAD),
        (0, Action.STOP, 0, Status.UNKNOWN_PAYLOAD),
        (Payload.PUMP_A, Action.OPEN, 50, Status.UNKNOWN_ACTION),
        (Payload.GRIPPER_A, Action.PUMP_ON, 50, Status.UNKNOWN_ACTION),
        (Payload.GRIPPER_A, 99, 50, Status.UNKNOWN_ACTION),
        (Payload.PUMP_A, Action.PUMP_ON, 101, Status.BAD_PARAM),
    ],
)
def test_validate_command(payload, action, param, expected):
    assert validate_command(payload, action, param) == expected


# ---- the stream decoder ---------------------------------------------------
def test_frame_split_across_reads():
    data = encode(command(4, Payload.GRIPPER_A, Action.OPEN))
    decoder = FrameDecoder()
    frames = []
    for byte in data:
        frames += decoder.feed(bytes([byte]))
    assert frames == [command(4, Payload.GRIPPER_A, Action.OPEN)]


def test_several_frames_in_one_read():
    a, b = ping(1), ping(2)
    assert FrameDecoder().feed(encode(a) + encode(b)) == [a, b]


def test_garbage_before_a_frame_is_skipped():
    decoder = FrameDecoder()
    assert decoder.feed(b"\x00\x13\x37" + encode(ping(5))) == [ping(5)]
    assert decoder.dropped_bytes == 3


def test_corrupted_frame_is_dropped_and_the_next_one_survives():
    bad = bytearray(encode(command(1, Payload.PUMP_A, Action.PUMP_ON)))
    bad[5] ^= 0xFF  # damage a payload byte
    decoder = FrameDecoder()
    assert decoder.feed(bytes(bad) + encode(ping(2))) == [ping(2)]
    assert decoder.crc_errors >= 1


def test_false_start_byte_does_not_lose_the_real_frame():
    decoder = FrameDecoder()
    assert decoder.feed(bytes([SOF, 2]) + encode(ping(6))) == [ping(6)]


def test_impossible_length_is_rejected():
    decoder = FrameDecoder()
    assert decoder.feed(bytes([SOF, 0xFF]) + encode(ping(1))) == [ping(1)]
    assert decoder.bad_lengths >= 1


def test_noise_does_not_accumulate_in_memory():
    decoder = FrameDecoder()
    assert decoder.feed(bytes(10_000)) == []
    assert decoder.dropped_bytes == 10_000