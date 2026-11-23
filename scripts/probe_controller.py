"""Print live controller values so you can fill in a mapping profile."""
import time

from rov_gcs.input.gamepad import GamepadReader


def main():
    pad = GamepadReader()
    pad.start()
    print("Plug in or move the controller. Ctrl+C to quit.")
    last = None
    try:
        while True:
            for connected, name in pad.poll_events():
                print(("CONNECTED: " if connected else "DISCONNECTED: ") + name)
            raw = pad.read()
            state = (
                {i: round(v, 2) for i, v in raw.axes.items() if abs(v) > 0.05},
                sorted(i for i, v in raw.buttons.items() if v),
                {i: h for i, h in raw.hats.items() if h != (0, 0)},
            )
            if state != last:
                print(f"axes={state[0]}  buttons={state[1]}  hats={state[2]}")
                last = state
            time.sleep(0.02)
    except KeyboardInterrupt:
        pad.stop()


if __name__ == "__main__":
    main()