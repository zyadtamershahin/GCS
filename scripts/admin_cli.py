"""Send one admin command to the bottomside.

Examples:
    python scripts/admin_cli.py status
    python scripts/admin_cli.py restart_service --service bridge
    python scripts/admin_cli.py reboot --yes
"""
import argparse
import json

from rov_gcs.admin.client import AdminClient
from rov_gcs.admin.protocol import resolve_token
from rov_gcs.core.config import load_config


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["status", "restart_service", "power_off", "reboot"])
    parser.add_argument("--service", help="logical service name (for restart_service)")
    parser.add_argument("--yes", action="store_true", help="confirm power_off / reboot")
    parser.add_argument("--host", help="override admin.host from the config")
    parser.add_argument("--config", default="config/settings.yaml")
    args = parser.parse_args()

    admin = load_config(args.config)["admin"]
    client = AdminClient(
        args.host or admin["host"], int(admin["port"]), resolve_token(admin), float(admin["timeout_s"])
    )
    params = {}
    if args.service:
        params["service"] = args.service
    if args.yes:
        params["confirm"] = True
    reply = client.send(args.command, **params)
    print(json.dumps(reply, indent=2))
    raise SystemExit(0 if reply["ok"] else 1)


if __name__ == "__main__":
    main()