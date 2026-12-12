class Backoff:
    """Reconnect delays that grow by `factor` up to a maximum: 0.5, 1, 2, 4, 8, 8, ..."""

    def __init__(self, initial: float, maximum: float, factor: float = 2.0):
        if initial <= 0 or maximum < initial or factor < 1.0:
            raise ValueError("need 0 < initial <= maximum and factor >= 1")
        self._initial = initial
        self._maximum = maximum
        self._factor = factor
        self._delay = initial

    def next_delay(self) -> float:
        delay = self._delay
        self._delay = min(self._delay * self._factor, self._maximum)
        return delay

    def reset(self) -> None:
        self._delay = self._initial