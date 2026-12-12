"""Human-readable logging of every frame the bridge handles (R26)."""

import logging
from logging.handlers import RotatingFileHandler

from rov_gcs.mnflty.protocol import Action, ErrorCode, Frame, MsgType, Payload, Status, encode

TRAFFIC_LOGGER = "mnflty.traffic"


def _name(enum_class, value: int) -> str:
    try:
        return enum_class(value).name
    except ValueError:
        return f"?{value}"


def describe(frame: Frame) -> str:
    kind = _name(MsgType, frame.msg_type)
    data = frame.payload
    if frame.msg_type == MsgType.COMMAND and len(data) == 3:
        return f"{kind} seq={frame.seq} {_name(Payload, data[0])} {_name(Action, data[1])} power={data[2]}"
    if frame.msg_type == MsgType.REPLY and len(data) == 3:
        return (
            f"{kind} seq={frame.seq} {_name(Payload, data[0])} "
            f"{_name(Action, data[1])} -> {_name(Status, data[2])}"
        )
    if frame.msg_type == MsgType.ERROR and len(data) == 1:
        return f"{kind} seq={frame.seq} {_name(ErrorCode, data[0])}"
    return f"{kind} seq={frame.seq}" + (f" payload={data.hex()}" if data else "")


def log_frame(direction: str, frame: Frame, note: str = "") -> None:
    suffix = f" ({note})" if note else ""
    logging.getLogger(TRAFFIC_LOGGER).info(
        "%-22s %s%s  [%s]", direction, describe(frame), suffix, encode(frame).hex()
    )


def setup_traffic_log(path, max_bytes: int = 2_000_000, backups: int = 5) -> logging.Logger:
    """Send all traffic lines to their own rotating file (not the console)."""
    logger = logging.getLogger(TRAFFIC_LOGGER)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
    handler = RotatingFileHandler(path, maxBytes=max_bytes, backupCount=backups, encoding="utf-8")
    handler.setFormatter(
        logging.Formatter("%(asctime)s.%(msecs)03d %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    )
    logger.addHandler(handler)
    return logger