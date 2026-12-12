from rov_gcs.mnflty.protocol import (
    Action,
    ErrorCode,
    Payload,
    Status,
    command,
    error_frame,
    ping,
    pong,
    reply,
)
from rov_gcs.mnflty.router import BridgeRouter


def make(*client_ids):
    router = BridgeRouter()
    for client_id in client_ids:
        router.add_client(client_id)
    return router


def test_forward_renumbers_but_keeps_type_and_payload():
    original = command(200, Payload.GRIPPER_A, Action.CLOSE, 50)
    forwarded = make(1).forward(1, original, 0.0)
    assert forwarded.seq == 1
    assert forwarded.msg_type == original.msg_type
    assert forwarded.payload == original.payload


def test_reply_is_routed_back_with_the_clients_own_seq():
    router = make(1)
    forwarded = router.forward(1, command(5, Payload.GRIPPER_A, Action.CLOSE), 0.0)
    answer = reply(forwarded.seq, Payload.GRIPPER_A, Action.CLOSE, Status.OK)
    assert router.route_reply(answer) == [(1, reply(5, Payload.GRIPPER_A, Action.CLOSE, Status.OK))]
    assert router.pending_count == 0


def test_two_clients_using_the_same_seq_do_not_collide():
    router = make(1, 2)
    a = router.forward(1, ping(5), 0.0)
    b = router.forward(2, ping(5), 0.0)
    assert a.seq != b.seq
    assert router.route_reply(pong(b.seq)) == [(2, pong(5))]
    assert router.route_reply(pong(a.seq)) == [(1, pong(5))]


def test_unknown_seq_is_dropped_and_counted():
    router = make(1)
    assert router.route_reply(pong(99)) == []
    assert router.unmatched == 1


def test_late_duplicate_reply_is_dropped():
    router = make(1)
    forwarded = router.forward(1, ping(5), 0.0)
    router.route_reply(pong(forwarded.seq))
    assert router.route_reply(pong(forwarded.seq)) == []


def test_unsolicited_error_goes_to_every_client():
    router = make(1, 2)
    unsolicited = error_frame(0, ErrorCode.BAD_CRC)
    assert router.route_reply(unsolicited) == [(1, unsolicited), (2, unsolicited)]


def test_requests_are_not_routed_as_replies():
    assert make(1).route_reply(command(1, Payload.PUMP_A, Action.STOP)) == []


def test_removing_a_client_forgets_its_requests():
    router = make(1)
    forwarded = router.forward(1, ping(5), 0.0)
    router.remove_client(1)
    assert router.pending_count == 0
    assert router.route_reply(pong(forwarded.seq)) == []


def test_unanswered_requests_expire():
    router = make(1)
    router.forward(1, ping(5), 0.0)
    assert router.expire(1.0, 1.5) == []
    assert router.expire(2.0, 1.5) == [(1, 5)]
    assert router.pending_count == 0


def test_fail_all_returns_everything_pending():
    router = make(1, 2)
    router.forward(1, ping(5), 0.0)
    router.forward(2, ping(6), 0.0)
    assert sorted(router.fail_all()) == [(1, 5), (2, 6)]
    assert router.pending_count == 0


def test_sequence_numbers_stay_in_1_to_255_and_wrap():
    router = make(1)
    seen = set()
    for i in range(600):
        forwarded = router.forward(1, ping(i % 256), 0.0)
        assert 1 <= forwarded.seq <= 255
        seen.add(forwarded.seq)
        router.route_reply(pong(forwarded.seq))
    assert seen == set(range(1, 256))


def test_too_many_outstanding_requests_evicts_the_oldest():
    router = make(1)
    for i in range(256):
        router.forward(1, ping(i % 256), float(i))
    assert router.pending_count == 255