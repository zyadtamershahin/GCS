from rov_gcs.core.events import ArmRequest, ModeRequest

BUTTON_ACTIONS = {
    "arm": ArmRequest(True),
    "disarm": ArmRequest(False),
    "mode_manual": ModeRequest("MANUAL"),
    "mode_stabilize": ModeRequest("STABILIZE"),
    "mode_depth_hold": ModeRequest("ALT_HOLD"),  # ArduSub's name for depth hold
}


class ActionTranslator:
    """Turns logical button states into one-shot requests on the rising edge."""

    def __init__(self):
        self._previous = {}

    def process(self, buttons: dict) -> list:
        events = []
        for name, event in BUTTON_ACTIONS.items():
            pressed = bool(buttons.get(name, False))
            if pressed and not self._previous.get(name, False):
                events.append(event)
            self._previous[name] = pressed
        return events