"""MNFLTY wire protocol (R25): frames, payload/action table, CRC and a stream decoder.

Frame:  SOF(0xAA) LEN TYPE SEQ PAYLOAD... CRC_HI CRC_LO
LEN counts TYPE + SEQ + PAYLOAD. The CRC-16/CCITT-FALSE covers LEN..PAYLOAD.
The Arduino program in arduino/mnflty/mnflty.ino must match this file.
"""

from dataclasses import dataclass
from enum import IntEnum

SOF = 0xAA
MAX_PAYLOAD = 16
MAX_POWER = 100


class MsgType(IntEnum):
    PING = 0x01
    COMMAND = 0x02
    PONG = 0x81
    REPLY = 0x82
    ERROR = 0x83


class Payload(IntEnum):
    GRIPPER_A = 1
    GRIPPER_B = 2
    PUMP_A = 3
    PUMP_B = 4


class Action(IntEnum):
    STOP = 0
    OPEN = 1
    CLOSE = 2
    PUMP_ON = 3


class Status(IntEnum):
    OK = 0
    UNKNOWN_PAYLOAD = 1
    UNKNOWN_ACTION = 2
    BAD_PARAM = 3


class ErrorCode(IntEnum):
    BAD_CRC = 1
    BAD_LENGTH = 2
    UNKNOWN_TYPE = 3


VALID_ACTIONS = {
    Payload.GRIPPER_A: {Action.STOP, Action.OPEN, Action.CLOSE},
    Payload.GRIPPER_B: {Action.STOP, Action.OPEN, Action.CLOSE},
    Payload.PUMP_A: {Action.STOP, Action.PUMP_ON},
    Payload.PUMP_B: {Action.STOP, Action.PUMP_ON},
}


def crc16(data: bytes, crc: int = 0xFFFF) -> int:
    """CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF)."""
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = (crc << 1) ^ 0x1021 if crc & 0x8000 else crc << 1
            crc &= 0xFFFF
    return crc


@dataclass(frozen=True)
class Frame:
    msg_type: int
    seq: int
    payload: bytes = b""


def encode(frame: Frame) -> bytes:
    if not 0 <= frame.seq <= 255:
        raise ValueError(f"seq must be 0..255, got {frame.seq}")
    if len(frame.payload) > MAX_PAYLOAD:
        raise ValueError(f"payload too long ({len(frame.payload)} > {MAX_PAYLOAD})")
    body = bytes([len(frame.payload) + 2, frame.msg_type, frame.seq]) + frame.payload
    return bytes([SOF]) + body + crc16(body).to_bytes(2, "big")


# ---- building frames --------------------------------------------------------
def ping(seq: int) -> Frame:
    return Frame(MsgType.PING, seq)


def pong(seq: int) -> Frame:
    return Frame(MsgType.PONG, seq)


def command(seq: int, payload: int, action: int, param: int = MAX_POWER) -> Frame:
    return Frame(MsgType.COMMAND, seq, bytes([payload, action, param]))


def reply(seq: int, payload: int, action: int, status: int) -> Frame:
    return Frame(MsgType.REPLY, seq, bytes([payload, action, status]))


def error_frame(seq: int, code: int) -> Frame:
    return Frame(MsgType.ERROR, seq, bytes([code]))


# ---- reading frames ---------------------------------------------------------
def parse_command(frame: Frame) -> tuple:
    """Return (payload, action, param) as plain ints, or raise ValueError."""
    if frame.msg_type != MsgType.COMMAND or len(frame.payload) != 3:
        raise ValueError("not a well-formed COMMAND frame")
    return frame.payload[0], frame.payload[1], frame.payload[2]


def parse_reply(frame: Frame) -> tuple:
    """Return (payload, action, status) as plain ints, or raise ValueError."""
    if frame.msg_type != MsgType.REPLY or len(frame.payload) != 3:
        raise ValueError("not a well-formed REPLY frame")
    return frame.payload[0], frame.payload[1], frame.payload[2]


def validate_command(payload: int, action: int, param: int) -> Status:
    """The same checks the microcontroller makes before moving anything."""
    if payload not in VALID_ACTIONS:
        return Status.UNKNOWN_PAYLOAD
    if action not in VALID_ACTIONS[payload]:
        return Status.UNKNOWN_ACTION
    if not 0 <= param <= MAX_POWER:
        return Status.BAD_PARAM
    return Status.OK


class FrameDecoder:
    """Turns a byte stream (TCP or serial) into frames. Survives noise and split reads."""

    def __init__(self):
        self._buf = bytearray()
        self.crc_errors = 0
        self.bad_lengths = 0
        self.dropped_bytes = 0

    def feed(self, data: bytes) -> list:
        self._buf.extend(data)
        frames = []
        while True:
            start = self._buf.find(SOF)
            if start < 0:
                self.dropped_bytes += len(self._buf)
                self._buf.clear()
                break
            if start > 0:
                self.dropped_bytes += start
                del self._buf[:start]
            if len(self._buf) < 2:
                break
            length = self._buf[1]
            if length < 2 or length > 2 + MAX_PAYLOAD:
                self.bad_lengths += 1
                self._skip_one_byte()
                continue
            total = length + 4  # SOF + LEN + (TYPE SEQ PAYLOAD) + CRC(2)
            if len(self._buf) < total:
                break
            body = bytes(self._buf[1 : 2 + length])  # LEN, TYPE, SEQ, PAYLOAD
            received_crc = int.from_bytes(self._buf[2 + length : total], "big")
            if crc16(body) != received_crc:
                self.crc_errors += 1
                self._skip_one_byte()  # that SOF may have been noise: rescan after it
                continue
            frames.append(Frame(body[1], body[2], bytes(body[3:])))
            del self._buf[:total]
        return frames

    def _skip_one_byte(self) -> None:
        del self._buf[0]
        self.dropped_bytes += 1


class ErrorCode(IntEnum):
    BAD_CRC = 1
    BAD_LENGTH = 2
    UNKNOWN_TYPE = 3
    NO_DEVICE = 4  # sent by the bridge only (serial down or no answer), never by the Arduino