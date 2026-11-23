from dataclasses import dataclass, field
from pathlib import Path

import yaml

from rov_gcs.input.deadzone import apply_deadzone


@dataclass(frozen=True)
class AxisMapping:
    name: str
    scale: float = 1.0
    invert: bool = False
    deadzone: float = 0.10


def _clamp(value: float) -> float:
    return max(-1.0, min(1.0, value))


@dataclass(frozen=True)
class Profile:
    name: str
    match: tuple = ()
    axes: dict = field(default_factory=dict)      # raw axis index -> AxisMapping
    buttons: dict = field(default_factory=dict)   # raw button index -> logical name
    keys: dict = field(default_factory=dict)      # key -> (kind, name, value)

    @classmethod
    def from_dict(cls, data: dict, default_deadzone: float = 0.10) -> "Profile":
        if not isinstance(data, dict) or "name" not in data:
            raise ValueError("Profile must be a mapping with a 'name'")

        axes = {}
        for idx, spec in (data.get("axes") or {}).items():
            if "name" not in spec:
                raise ValueError(f"Axis {idx} in profile '{data['name']}' has no name")
            axes[int(idx)] = AxisMapping(
                name=spec["name"],
                scale=float(spec.get("scale", 1.0)),
                invert=bool(spec.get("invert", False)),
                deadzone=float(spec.get("deadzone", default_deadzone)),
            )

        buttons = {int(i): str(n) for i, n in (data.get("buttons") or {}).items()}

        keys = {}
        for key, target in (data.get("keyboard") or {}).items():
            if isinstance(target, str):
                keys[str(key)] = ("button", target, 1.0)
            else:
                keys[str(key)] = ("axis", target["axis"], float(target.get("value", 1.0)))

        return cls(
            name=str(data["name"]),
            match=tuple(data.get("match") or ()),
            axes=axes,
            buttons=buttons,
            keys=keys,
        )

    def to_dict(self) -> dict:
        """Plain-data form of this profile, suitable for writing to YAML."""
        keyboard = {}
        for key, (kind, name, value) in self.keys.items():
            keyboard[key] = name if kind == "button" else {"axis": name, "value": value}
        return {
            "name": self.name,
            "match": list(self.match),
            "axes": {
                idx: {
                    "name": m.name,
                    "scale": m.scale,
                    "invert": m.invert,
                    "deadzone": m.deadzone,
                }
                for idx, m in self.axes.items()
            },
            "buttons": dict(self.buttons),
            "keyboard": keyboard,
        }

    def matches(self, controller_name: str) -> bool:
        lowered = controller_name.lower()
        return any(m.lower() in lowered for m in self.match)

    def translate(self, raw_axes: dict, raw_buttons: dict, pressed_keys=()):
        """Raw device values -> (logical axes, logical buttons)."""
        axes = {}
        for idx, mapping in self.axes.items():
            value = apply_deadzone(raw_axes.get(idx, 0.0), mapping.deadzone)
            if mapping.invert:
                value = -value
            axes[mapping.name] = _clamp(value * mapping.scale)

        buttons = {name: bool(raw_buttons.get(idx, 0)) for idx, name in self.buttons.items()}

        for key in pressed_keys:
            target = self.keys.get(key)
            if target is None:
                continue
            kind, name, value = target
            if kind == "axis":
                axes[name] = _clamp(axes.get(name, 0.0) + value)
            else:
                buttons[name] = True
        return axes, buttons


def load_profile(path, default_deadzone: float = 0.10) -> Profile:
    path = Path(path)
    with path.open(encoding="utf-8") as f:
        return Profile.from_dict(yaml.safe_load(f), default_deadzone)