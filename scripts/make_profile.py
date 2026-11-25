"""Create a new mapping profile for your controller by copying an existing one.

Example:
    python scripts/make_profile.py --name my_pad --match "Logitech"
"""
import argparse

from rov_gcs.core.config import load_config
from rov_gcs.core.event_bus import EventBus
from rov_gcs.input.profile_manager import ProfileManager
from rov_gcs.input.profile_tools import clone_profile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True, help="new profile name (letters, digits, - _)")
    parser.add_argument("--match", nargs="+", required=True,
                        help="part of the controller name printed by probe_controller.py")
    parser.add_argument("--source", default="default", help="profile to copy (default: default)")
    parser.add_argument("--config", default="config/settings.yaml")
    args = parser.parse_args()

    inp = load_config(args.config)["input"]
    manager = ProfileManager(
        inp["profiles_dir"], EventBus(), inp["default_profile"], inp["default_deadzone"]
    )
    path = clone_profile(manager, args.source, args.name, args.match)
    print(f"Saved {path}. Edit it to adjust axes and buttons; changes apply without a restart.")


if __name__ == "__main__":
    main()