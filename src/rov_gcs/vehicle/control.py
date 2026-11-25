NEUTRAL = (0, 0, 500, 0)  # x, y, z, r with nothing pressed


def _clamp(value: float, low: float = -1.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def to_manual_control(axes: dict, gain: float = 1.0) -> tuple:
    """Logical axes (-1..1) -> MANUAL_CONTROL (x, y, z, r). gain limits max thrust."""
    gain = _clamp(gain, 0.0, 1.0)

    def a(name: str) -> float:
        return _clamp(axes.get(name, 0.0)) * gain

    return (
        round(a("surge") * 1000),
        round(a("sway") * 1000),
        round(500 + a("heave") * 500),
        round(a("yaw") * 1000),
    )