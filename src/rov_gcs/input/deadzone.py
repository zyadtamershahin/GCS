def apply_deadzone(value: float, deadzone: float) -> float:
    """Zero out small values and rescale the rest so output spans -1..1 smoothly."""
    if not 0.0 <= deadzone < 1.0:
        raise ValueError(f"deadzone must be in [0, 1), got {deadzone}")
    magnitude = abs(value)
    if magnitude <= deadzone:
        return 0.0
    scaled = (min(magnitude, 1.0) - deadzone) / (1.0 - deadzone)
    return scaled if value > 0 else -scaled