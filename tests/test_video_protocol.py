import random

import pytest

from rov_gcs.video.protocol import (
    HEADER,
    MAGIC,
    Reassembler,
    is_newer,
    make_packets,
    parse_packet,
)


def make(frame_id=1, size=3000, chunk=1000, camera=0, session=7, ts=123456):
    jpeg = random.Random(frame_id).randbytes(size)
    return jpeg, make_packets(camera, session, frame_id, ts, jpeg, chunk)


def feed(reassembler, datagrams):
    results = []
    for datagram in datagrams:
        done = reassembler.add(parse_packet(datagram))
        if done is not None:
            results.append(done)
    return results


def test_header_size():
    assert HEADER.size == 19


def test_frame_is_split_into_chunks_that_fit_the_mtu():
    _, datagrams = make(size=2500, chunk=1000)
    assert len(datagrams) == 3
    assert all(len(d) <= HEADER.size + 1000 for d in datagrams)
    packets = [parse_packet(d) for d in datagrams]
    assert [p.index for p in packets] == [0, 1, 2]
    assert {p.count for p in packets} == {3}
    assert len(packets[-1].data) == 500


def test_round_trip_in_order():
    jpeg, datagrams = make()
    assert feed(Reassembler(), datagrams) == [(123456, jpeg)]


def test_round_trip_when_packets_arrive_shuffled():
    jpeg, datagrams = make(size=8000)
    random.Random(1).shuffle(datagrams)
    assert feed(Reassembler(), datagrams) == [(123456, jpeg)]


def test_lost_chunk_drops_that_frame_and_the_next_one_still_arrives():
    _, first = make(frame_id=1)
    jpeg2, second = make(frame_id=2)
    reassembler = Reassembler()
    assert feed(reassembler, first[:1] + first[2:]) == []  # chunk 1 never arrives
    assert feed(reassembler, second) == [(123456, jpeg2)]
    assert reassembler.dropped_incomplete == 1


def test_late_chunks_of_an_old_frame_are_ignored():
    _, first = make(frame_id=1)
    jpeg2, second = make(frame_id=2)
    reassembler = Reassembler()
    feed(reassembler, first[:1])
    feed(reassembler, second)
    assert feed(reassembler, first[1:]) == []
    assert reassembler.stale == 2


def test_duplicate_chunks_are_harmless():
    jpeg, datagrams = make()
    assert feed(Reassembler(), [datagrams[0]] + datagrams) == [(123456, jpeg)]


def test_a_restarted_streamer_is_accepted_at_once():
    jpeg_old, old = make(frame_id=5000, session=1)
    jpeg_new, new = make(frame_id=0, session=2)
    reassembler = Reassembler()
    feed(reassembler, old)
    assert feed(reassembler, new) == [(123456, jpeg_new)]


def test_frame_numbers_wrap_around():
    assert is_newer(10, 5)
    assert not is_newer(5, 10)
    assert not is_newer(5, 5)
    assert is_newer(0, 65535)
    assert not is_newer(65535, 0)
    _, a = make(frame_id=65535)
    jpeg_b, b = make(frame_id=0)
    reassembler = Reassembler()
    feed(reassembler, a)
    assert feed(reassembler, b) == [(123456, jpeg_b)]


def test_inconsistent_chunk_count_is_ignored():
    _, three = make(frame_id=5, size=3000, chunk=1000)
    _, two = make(frame_id=5, size=2000, chunk=1000)
    reassembler = Reassembler()
    reassembler.add(parse_packet(three[0]))
    assert reassembler.add(parse_packet(two[1])) is None
    assert reassembler.malformed == 1


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"VF",
        HEADER.pack(b"XX", 0, 1, 1, 0, 1, 5) + b"x",  # wrong magic
        HEADER.pack(MAGIC, 9, 1, 1, 0, 1, 5) + b"x",  # camera out of range
        HEADER.pack(MAGIC, 0, 1, 1, 3, 3, 5) + b"x",  # index == count
        HEADER.pack(MAGIC, 0, 1, 1, 0, 0, 5) + b"x",  # count 0
        HEADER.pack(MAGIC, 0, 1, 1, 0, 1, 5),  # no data
    ],
)
def test_invalid_datagrams_are_rejected(data):
    assert parse_packet(data) is None


@pytest.mark.parametrize(
    "kwargs",
    [
        {"jpeg": b""},
        {"jpeg": b"x", "camera": 4},
        {"jpeg": b"x", "chunk_bytes": 0},
        {"jpeg": b"x", "frame_id": 70000},
        {"jpeg": bytes(70000), "chunk_bytes": 1},  # more than 65535 chunks
    ],
)
def test_make_packets_rejects_bad_input(kwargs):
    args = {"camera": 0, "session": 1, "frame_id": 0, "capture_us": 0}
    args.update(kwargs)
    with pytest.raises(ValueError):
        make_packets(**args)