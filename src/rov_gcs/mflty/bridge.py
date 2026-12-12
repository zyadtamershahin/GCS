"""MNFLTY bridge (R26): the bottomside program between the GCS and the Arduino.

Transport choice: TCP between GCS and bridge.
- Payload commands are rare and tiny, so TCP's overhead is irrelevant.
- A "close gripper" command must not be lost or reordered; TCP guarantees both.
- The GCS client (R27) must report connection state and reconnect with back-off;
  TCP gives connect/disconnect events for free, where UDP would need them built.
- Several clients simply mean several accepted connections.
The same binary frames travel over TCP and over serial, so the bridge only forwards.
"""

import argparse
import itertools
import logging
import queue
import socket
import socketserver
import threading
import time

from rov_gcs.core.config import load_config
from rov_gcs.core.logging_setup import setup_logging
from rov_gcs.mnflty.protocol import ErrorCode, FrameDecoder, MsgType, encode, error_frame
from rov_gcs.mnflty.router import BridgeRouter
from rov_gcs.mnflty.traffic import log_frame, setup_traffic_log

log = logging.getLogger(__name__)


class BridgeCore:
    """Routing, serial I/O and serial reconnection. ONE thread calls step()."""

    def __init__(self, link, retry_s: float, settle_s: float, device_timeout_s: float):
        self._link = link
        self._retry = retry_s
        self._settle = settle_s
        self._device_timeout = device_timeout_s
        self._router = BridgeRouter()
        self._decoder = FrameDecoder()
        self._seen_crc_errors = 0
        self._inbox = queue.Queue()
        self._clients = {}
        self._serial_up = False
        self._ready_at = 0.0
        self._next_open = 0.0
        self._open_failure_logged = False

    # ---- called from network threads (thread-safe: they only use the inbox) ----
    def client_connected(self, client) -> None:
        self._inbox.put(("connect", client))

    def client_frame(self, client_id: int, frame) -> None:
        self._inbox.put(("frame", client_id, frame))

    def client_gone(self, client_id: int) -> None:
        self._inbox.put(("gone", client_id))

    # ---- core thread only ------------------------------------------------------
    @property
    def pending_count(self) -> int:
        return self._router.pending_count

    def step(self, now: float) -> None:
        self._ensure_serial(now)
        self._drain_inbox(now)
        self._read_serial(now)
        for client_id, seq in self._router.expire(now, self._device_timeout):
            log.warning("No reply from the device to client %d (seq %d)", client_id, seq)
            self._send(client_id, error_frame(seq, ErrorCode.NO_DEVICE))

    def close(self) -> None:
        try:
            self._link.close()
        except OSError:
            log.exception("Error closing the serial port")

    def _ensure_serial(self, now: float) -> None:
        if self._serial_up or now < self._next_open:
            return
        try:
            self._link.open()
        except (OSError, ValueError) as exc:
            if not self._open_failure_logged:
                log.warning("Cannot open the serial port (%s); retrying every %.1f s", exc, self._retry)
                self._open_failure_logged = True
            self._next_open = now + self._retry
            return
        self._serial_up = True
        self._ready_at = now + self._settle
        self._decoder = FrameDecoder()
        self._seen_crc_errors = 0
        self._open_failure_logged = False
        log.info("Serial port open (waiting %.1f s for the Arduino to start)", self._settle)

    def _drain_inbox(self, now: float) -> None:
        while True:
            try:
                item = self._inbox.get_nowait()
            except queue.Empty:
                return
            if item[0] == "connect":
                client = item[1]
                self._clients[client.id] = client
                self._router.add_client(client.id)
                log.info("%d client(s) connected", len(self._clients))
            elif item[0] == "gone":
                self._clients.pop(item[1], None)
                self._router.remove_client(item[1])
                log.info("%d client(s) connected", len(self._clients))
            else:
                self._on_client_frame(item[1], item[2], now)

    def _on_client_frame(self, client_id: int, frame, now: float) -> None:
        if client_id not in self._clients:
            return
        log_frame(f"client#{client_id} -> bridge", frame)
        if frame.msg_type not in (MsgType.PING, MsgType.COMMAND):
            self._send(client_id, error_frame(frame.seq, ErrorCode.UNKNOWN_TYPE))
            return
        if not (self._serial_up and now >= self._ready_at):
            self._send(client_id, error_frame(frame.seq, ErrorCode.NO_DEVICE))
            return
        forwarded = self._router.forward(client_id, frame, now)
        try:
            self._link.write(encode(forwarded))
        except OSError as exc:
            self._serial_lost(now, f"write failed: {exc}")  # also answers this request
            return
        log_frame("bridge -> serial", forwarded, f"from client#{client_id} seq {frame.seq}")

    def _read_serial(self, now: float) -> None:
        if not self._serial_up:
            return
        try:
            data = self._link.read()
        except OSError as exc:
            self._serial_lost(now, f"read failed: {exc}")
            return
        for frame in self._decoder.feed(data):
            log_frame("serial -> bridge", frame)
            deliveries = self._router.route_reply(frame)
            if not deliveries:
                log.debug("Unmatched frame from the Arduino (seq %d)", frame.seq)
            for client_id, answer in deliveries:
                self._send(client_id, answer)
        if self._decoder.crc_errors > self._seen_crc_errors:
            self._seen_crc_errors = self._decoder.crc_errors
            log.warning("CRC error on the serial line (%d so far)", self._seen_crc_errors)

    def _serial_lost(self, now: float, reason: str) -> None:
        log.warning("Serial port lost: %s", reason)
        self.close()
        self._serial_up = False
        self._next_open = now + self._retry
        for client_id, seq in self._router.fail_all():
            self._send(client_id, error_frame(seq, ErrorCode.NO_DEVICE))

    def _send(self, client_id: int, frame) -> None:
        client = self._clients.get(client_id)
        if client is not None:
            log_frame(f"bridge -> client#{client_id}", frame)
            client.send(frame)


class ClientConnection:
    """One network client: a reader loop (the handler thread) plus a writer thread."""

    def __init__(self, client_id: int, sock, address, core: BridgeCore, idle_s: float):
        self.id = client_id
        self._sock = sock
        self._address = address
        self._core = core
        self._idle_s = idle_s
        self._outbox = queue.Queue(maxsize=256)
        self._closed = threading.Event()

    def send(self, frame) -> None:
        """Called by the core thread. Never blocks: a client that can't keep up is dropped."""
        if self._closed.is_set():
            return
        try:
            self._outbox.put_nowait(encode(frame))
        except queue.Full:
            log.warning("Client %d is too slow; disconnecting it", self.id)
            self.close()

    def close(self) -> None:
        if self._closed.is_set():
            return
        self._closed.set()
        try:
            self._sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self._sock.close()
        except OSError:
            pass
        try:
            self._outbox.put_nowait(None)  # wake the writer so it can exit
        except queue.Full:
            pass

    def _write_loop(self) -> None:
        while True:
            data = self._outbox.get()
            if data is None or self._closed.is_set():
                return
            try:
                self._sock.sendall(data)
            except OSError:
                self.close()
                return

    def run(self) -> None:
        log.info("Client %d connected from %s:%s", self.id, *self._address[:2])
        self._core.client_connected(self)
        threading.Thread(target=self._write_loop, name=f"client-{self.id}-writer", daemon=True).start()
        decoder = FrameDecoder()
        self._sock.settimeout(0.5)
        last_rx = time.monotonic()
        try:
            while not self._closed.is_set():
                try:
                    data = self._sock.recv(1024)
                except socket.timeout:
                    if time.monotonic() - last_rx > self._idle_s:
                        log.warning("Client %d sent nothing for %.0f s; dropping it", self.id, self._idle_s)
                        break
                    continue
                except OSError:
                    break
                if not data:
                    break
                last_rx = time.monotonic()
                for frame in decoder.feed(data):
                    self._core.client_frame(self.id, frame)
        finally:
            self.close()
            self._core.client_gone(self.id)
            log.info("Client %d disconnected", self.id)


class _Handler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        server = self.server
        client = ClientConnection(
            next(server.ids), self.request, self.client_address, server.core, server.idle_s
        )
        server.track(client)
        try:
            client.run()
        finally:
            server.untrack(client)


class BridgeServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address, core: BridgeCore, idle_s: float):
        self.core = core
        self.idle_s = idle_s
        self.ids = itertools.count(1)
        self._clients = set()
        self._lock = threading.Lock()
        super().__init__(address, _Handler)

    def track(self, client) -> None:
        with self._lock:
            self._clients.add(client)

    def untrack(self, client) -> None:
        with self._lock:
            self._clients.discard(client)

    def close_clients(self) -> None:
        with self._lock:
            clients = list(self._clients)
        for client in clients:
            client.close()


class MnfltyBridge:
    """Starts and stops the core thread and the TCP server."""

    def __init__(self, cfg: dict, link, port: int | None = None, clock=time.monotonic):
        m = cfg["mnflty"]
        self._clock = clock
        self.core = BridgeCore(
            link, float(m["serial_retry_s"]), float(m["serial_settle_s"]), float(m["device_timeout_s"])
        )
        listen_port = int(m["port"]) if port is None else port
        self._server = BridgeServer((m["bind_host"], listen_port), self.core, float(m["client_idle_s"]))
        self._stop = threading.Event()
        self._threads = []

    @property
    def address(self) -> tuple:
        return self._server.server_address

    def start(self) -> None:
        self._threads = [
            threading.Thread(target=self._core_loop, name="mnflty-core", daemon=True),
            threading.Thread(
                target=self._server.serve_forever,
                kwargs={"poll_interval": 0.1},
                name="mnflty-accept",
                daemon=True,
            ),
        ]
        for thread in self._threads:
            thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._threads:
            self._server.shutdown()
        self._server.close_clients()
        self._server.server_close()
        for thread in self._threads:
            thread.join(timeout=2)
        self.core.close()

    def _core_loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.core.step(self._clock())
            except Exception:
                log.exception("Bridge core error")
                self._stop.wait(0.05)
            self._stop.wait(0.002)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="MNFLTY bridge (runs on the bottomside)")
    parser.add_argument("--config", default="config/settings.yaml")
    parser.add_argument(
        "--simulate", action="store_true", help="use a software Arduino instead of a serial port"
    )
    args = parser.parse_args(argv)

    cfg = load_config(args.config)
    setup_logging(cfg["logging"]["level"], "mnflty_bridge.log")
    m = cfg["mnflty"]
    setup_traffic_log(m["log_file"])

    if args.simulate:
        from rov_gcs.mnflty.fake_serial import FakeSerialLink

        link = FakeSerialLink()
    else:
        from rov_gcs.mnflty.serial_link import PySerialLink

        link = PySerialLink(m["serial_port"], int(m["baud"]))

    bridge = MnfltyBridge(cfg, link)
    bridge.start()
    host, port = bridge.address[:2]
    log.info("MNFLTY bridge listening on %s:%s (%s)", host, port, "SIMULATED device" if args.simulate else m["serial_port"])
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        log.info("Bridge stopping")
    finally:
        bridge.stop()


if __name__ == "__main__":
    main()