from rov_gcs.core.events import PayloadRequest
from rov_gcs.mnflty.protocol import Action, Payload

PAYLOAD_BUTTONS = {
    "gripper_a_open": (Payload.GRIPPER_A, Action.OPEN),
    "gripper_a_close": (Payload.GRIPPER_A, Action.CLOSE),
    "gripper_b_open": (Payload.GRIPPER_B, Action.OPEN),
    "gripper_b_close": (Payload.GRIPPER_B, Action.CLOSE),
    "pump_a": (Payload.PUMP_A, Action.PUMP_ON),
    "pump_b": (Payload.PUMP_B, Action.PUMP_ON),
}


class PayloadButtons:
    """Hold a button to run a payload, release it to stop it. One request per change."""

    def __init__(self):
        self._current = {payload: Action.STOP for payload in Payload}

    def process(self, buttons: dict) -> list:
        wanted = {payload: Action.STOP for payload in Payload}
        for name, (payload, action) in PAYLOAD_BUTTONS.items():
            if buttons.get(name):
                wanted[payload] = action
        requests = []
        for payload, action in wanted.items():
            if action != self._current[payload]:
                self._current[payload] = action
                requests.append(PayloadRequest(payload, action))
        return requests