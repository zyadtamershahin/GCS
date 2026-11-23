from dataclasses import dataclass, field


@dataclass(frozen=True)
class RawInput:
    """One snapshot of a controller, using the device's own numbering."""

    axes: dict = field(default_factory=dict)     # index -> -1.0 .. 1.0
    buttons: dict = field(default_factory=dict)  # index -> 0 or 1
    hats: dict = field(default_factory=dict)     # index -> (x, y), D-pad