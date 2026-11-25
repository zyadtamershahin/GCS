import argparse
import logging
import socketserver

from rov_gcs.admin.control import DryRunControl, SystemdControl
from rov_gcs.admin.handler import AdminCommandHandler
from rov_gcs.admin.protocol import MAX_LINE, decode, encode, resolve_token
from rov_gcs.core.config import load_config
from rov_gcs.core.logging_setup import setup_logging

log = logging.getLogger(__name__)


class _RequestHandler(socketserver.StreamRequestHandler):
    def setup(self) -> None:
        self.timeout = self.server.client_timeout  # idle clients can't hold a thread forever
        super().setup()

    def handle(self) -> None:
        try:
            line = self.rfile.readline(MAX_LINE + 1)
            if not line:
                return
            if len(line) > MAX_LINE:
                response = {"ok": False, "message": "request too long", "data": {}}
            else:
                try:
                    request = decode(line)
                except ValueError:
                    response = {"ok": False, "message": "malformed request", "data": {}}
                else:
                    response = self.server.command_handler.handle(request)
            self.wfile.write(encode(response))
        except OSError as exc:  # includes timeouts and dropped connections
            log.warning("Admin connection from %s failed: %s", self.client_address[0], exc)


class AdminServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address, command_handler, client_timeout: float = 5.0):
        self.command_handler = command_handler
        self.client_timeout = client_timeout
        super().__init__(address, _RequestHandler)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="ROV bottomside admin server")
    parser.add_argument("--config", default="config/settings.yaml")
    parser.add_argument("--dry-run", action="store_true", help="log actions instead of running them")
    args = parser.parse_args(argv)

    cfg = load_config(args.config)
    setup_logging(cfg["logging"]["level"], "admin_server.log")
    admin = cfg["admin"]

    token = resolve_token(admin)
    if not token:
        raise SystemExit("Admin token is empty: set admin.token or ROV_ADMIN_TOKEN")
    if token == "change-me":
        log.warning("Using the placeholder token! Set ROV_ADMIN_TOKEN before real use.")

    if args.dry_run:
        control = DryRunControl()
    else:
        control = SystemdControl(prefix=["sudo", "-n"] if admin.get("sudo") else [])
    handler = AdminCommandHandler(token, admin["services"], control)
    server = AdminServer(
        (admin["bind_host"], int(admin["port"])), handler, float(admin["timeout_s"])
    )
    log.info(
        "Admin server on %s:%s (%s)",
        admin["bind_host"],
        admin["port"],
        "DRY RUN" if args.dry_run else "live",
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("Admin server stopping")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()