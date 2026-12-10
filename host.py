from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address, ip_network
from pathlib import Path
from threading import BoundedSemaphore, Lock
from time import monotonic
import errno
import hmac
import json
import re
import secrets
import socket

from wsproto import ConnectionType, WSConnection
from wsproto.events import AcceptConnection, BytesMessage, CloseConnection, Ping, Request, TextMessage
from wsproto.utilities import LocalProtocolError, RemoteProtocolError


PORT = 8765
PAIR_SECONDS = 300
RESUME_SECONDS = 300
DRAG_SECONDS = 1.75
TEXT_LIMIT = 1024
LOCAL_NETWORKS = tuple(map(ip_network, (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "127.0.0.0/8",
)))
WEB = Path(__file__).with_name("web")
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}


def is_local(address):
    return any(ip_address(address) in network for network in LOCAL_NETWORKS)


def local_addresses():
    # A UDP connect selects the local route without transmitting a packet.
    primary = None
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))
            primary = probe.getsockname()[0]
        except OSError:
            pass
    try:
        candidates = socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        candidates = []
    addresses = [address for address in [primary, *candidates]
                 if address and not address.startswith("127.") and is_local(address)]
    return list(dict.fromkeys(addresses))


def valid_actions(actions):
    if not isinstance(actions, list) or not 1 <= len(actions) <= 8:
        return False
    for action in actions:
        if not isinstance(action, list) or not action:
            return False
        match action:
            case ["move" | "scroll", x, y] if all(type(n) is int and abs(n) <= 960 for n in (x, y)):
                continue
            case ["click", "left" | "right"]:
                continue
            case ["drag", pressed] if type(pressed) is bool:
                continue
            case _:
                return False
    return True


@dataclass
class Session:
    token: str
    address: str
    last_seen: float
    connection: object = None


class Controller:
    def __init__(self, mouse, text_focus=None):
        self.mouse = mouse
        self.text_focus = text_focus
        self.lock = Lock()
        self.session = None
        self.dragging = False
        self.drag_deadline = 0
        self.closed = False
        self.new_code()

    def new_code(self):
        self.code = f"{secrets.randbelow(1_000_000):06}"
        self.expires = monotonic() + PAIR_SECONDS
        self.attempts = 0

    def release_drag(self):
        self.drag_deadline = 0
        if self.dragging:
            try:
                self.mouse.drag(False)
                self.dragging = False
            except OSError:
                # Retry when Windows returns to the normal interactive desktop.
                pass

    def revoke(self, *, closing=False):
        with self.lock:
            self.closed |= closing
            self.session = None
            self.release_drag()
            self.new_code()

    def tick(self):
        with self.lock:
            now = monotonic()
            if self.dragging and now > self.drag_deadline:
                self.release_drag()
            if self.session and now - self.session.last_seen > RESUME_SECONDS:
                self.session = None
                self.new_code()
            if not self.session and now > self.expires:
                self.new_code()

    def snapshot(self):
        with self.lock:
            if self.session:
                return ("connected" if self.session.connection else "away", self.session.address)
            if self.attempts >= 8:
                return ("locked", "")
            return ("ready", self.code)

    def pair(self, code, address):
        with self.lock:
            if self.closed:
                return 503, {"error": "服务已关闭。"}
            if self.session:
                return 409, {"error": "已有手机配对，请在电脑端先断开。"}
            if self.attempts >= 8:
                return 429, {"error": "尝试次数过多，请在电脑端刷新配对码。"}
            if monotonic() > self.expires:
                return 403, {"error": "配对码已更新，请查看电脑上当前的配对码。"}
            self.attempts += 1
            if not hmac.compare_digest(self.code, code):
                return 403, {"error": "配对码不正确，请核对电脑上显示的号码。"}
            self.session = Session(secrets.token_urlsafe(32), address, monotonic())
            self.code = ""
            return 200, {"token": self.session.token}

    def attach(self, token, address, connection):
        with self.lock:
            if (not self.session or self.session.address != address
                    or not hmac.compare_digest(self.session.token, token)):
                return False
            self.release_drag()
            self.session.connection = connection
            self.session.last_seen = monotonic()
            return True

    def detach(self, connection):
        with self.lock:
            if self.session and self.session.connection is connection:
                self.release_drag()
                self.session.connection = None
                self.session.last_seen = monotonic()

    def send_text(self, message):
        request_id = message.get("id")
        if type(request_id) is not int or not 1 <= request_id <= 2_147_483_647:
            return {"type": "invalid"}

        text = message.get("text", "")
        backspaces = message.get("backspaces", 0)
        key = message.get("key")
        status = "invalid"
        if (isinstance(text, str) and len(text) <= TEXT_LIMIT
                and type(backspaces) is int and 0 <= backspaces <= TEXT_LIMIT
                and key in (None, "enter", "delete")
                and (text or backspaces or key)
                and not (key and (text or backspaces))):
            try:
                encoded = text.encode("utf-16-le")
            except UnicodeEncodeError:
                encoded = None
            if (encoded is not None and len(encoded) <= 2 * TEXT_LIMIT
                    and all(char in "\n\t" or ord(char) >= 32 and ord(char) != 127 for char in text)):
                status = self.mouse.type_text(text, backspaces, key)
        return {"type": "text-result", "id": request_id, "status": status}

    def focus_state(self):
        return self.text_focus.snapshot() if self.text_focus else None

    def receive(self, message, connection):
        with self.lock:
            if not self.session:
                return {"type": "revoked"}
            if self.session.connection is not connection:
                return {"type": "replaced"}
            self.session.last_seen = monotonic()
            if message.get("type") == "bye":
                self.release_drag()
                self.session = None
                self.new_code()
                return {"type": "revoked"}
            if message.get("type") == "ping":
                if self.dragging and self.drag_deadline and message.get("drag") is True:
                    self.drag_deadline = monotonic() + DRAG_SECONDS
                elif self.dragging:
                    self.release_drag()
                revision = message.get("revision")
                return {"type": "pong", "drag": self.dragging,
                        "revision": revision if type(revision) is int else None,
                        "focus": self.focus_state()}
            if message.get("type") == "text":
                return self.send_text(message)
            if message.get("type") != "input" or not valid_actions(message.get("actions")):
                return {"type": "invalid"}
            drag_changed = False
            try:
                for kind, *args in message["actions"]:
                    if kind == "move":
                        self.mouse.move(*args)
                    elif kind == "scroll":
                        self.mouse.scroll(*args)
                    elif kind == "click":
                        if not self.dragging or args[0] == "right":
                            self.mouse.click(*args)
                    else:
                        pressed = args[0]
                        if pressed != self.dragging or (pressed and not self.drag_deadline):
                            self.mouse.drag(pressed)
                            self.dragging = pressed
                        self.drag_deadline = monotonic() + DRAG_SECONDS if pressed else 0
                        drag_changed = True
            except OSError:
                self.release_drag()
                return {"type": "input-error"}
            if drag_changed:
                return {"type": "drag", "drag": self.dragging}
            return None


class LocalServer(ThreadingHTTPServer):
    allow_reuse_address = False
    request_queue_size = 16

    def __init__(self, address, controller):
        self.controller = controller
        self.assets = {url: ((WEB / name).read_bytes(), mimetype)
                       for url, (name, mimetype) in ASSETS.items()}
        self.slots = BoundedSemaphore(24)
        super().__init__(address, Handler)

    def verify_request(self, request, address):
        return is_local(address[0])

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def service_actions(self):
        self.controller.tick()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        self.connection.settimeout(5)
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def log_message(self, format, *args):
        pass

    def valid_host(self):
        address, port = self.connection.getsockname()
        host = self.headers.get("Host")
        return host == f"{address}:{port}" or (
            address == "127.0.0.1" and host == f"localhost:{port}"
        )

    def same_origin(self):
        return self.valid_host() and self.headers.get("Origin") == f"http://{self.headers['Host']}"

    def respond(self, status, body=b"", content_type="text/plain; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", (
            "default-src 'none'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; connect-src 'self' "
            f"ws://{self.connection.getsockname()[0]}:{self.server.server_port} "
            f"ws://localhost:{self.server.server_port}; base-uri 'none'; "
            "form-action 'none'; frame-ancestors 'none'"
        ))
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):
        if not self.valid_host():
            self.close_connection = True
            self.respond(403)
        elif self.path == "/control":
            if not self.same_origin() or self.headers.get("Upgrade", "").lower() != "websocket":
                self.respond(403)
                return
            self.serve_control()
        else:
            asset = self.server.assets.get(self.path)
            if asset:
                self.respond(200, *asset)
            elif self.path == "/favicon.ico":
                self.respond(204)
            else:
                self.respond(404)

    def do_POST(self):
        if self.path != "/pair" or not self.same_origin():
            self.close_connection = True
            self.respond(403)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 128 or self.headers.get_content_type() != "application/json":
                raise ValueError()
            data = json.loads(self.rfile.read(length))
            code = data.get("code") if isinstance(data, dict) else None
            if not isinstance(code, str) or not re.fullmatch("[0-9]{6}", code):
                raise ValueError()
        except (ValueError, UnicodeError):
            self.close_connection = True
            self.respond(400)
            return
        status, data = self.server.controller.pair(code, self.client_address[0])
        self.respond(status, json.dumps(data).encode(), "application/json")

    def serve_control(self):
        self.close_connection = True
        protocol = WSConnection(ConnectionType.SERVER)
        try:
            headers = [(name.encode("ascii"), value.encode("latin-1"))
                       for name, value in self.headers.items()]
            protocol.initiate_upgrade_connection(headers, self.path)
            if not any(isinstance(event, Request) for event in protocol.events()):
                raise ValueError()
        except (RemoteProtocolError, LocalProtocolError, ValueError):
            self.respond(400)
            return
        controller = self.server.controller
        fragments = []
        size = 0
        authorized = False
        deadline = monotonic() + 5
        try:
            self.wfile.write(protocol.send(AcceptConnection()))
            while True:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    break
                self.connection.settimeout(remaining)
                chunk = self.rfile.read1(4096)
                if not chunk:
                    break
                protocol.receive_data(chunk)
                for event in protocol.events():
                    if isinstance(event, CloseConnection):
                        self.wfile.write(protocol.send(event.response()))
                        return
                    if isinstance(event, Ping):
                        self.wfile.write(protocol.send(event.response()))
                    if isinstance(event, BytesMessage):
                        self.wfile.write(protocol.send(CloseConnection(code=1003)))
                        return
                    if not isinstance(event, TextMessage):
                        continue
                    size += len(event.data)
                    if size > 8192:
                        self.wfile.write(protocol.send(CloseConnection(code=1009)))
                        return
                    fragments.append(event.data)
                    if not event.message_finished:
                        continue
                    message = json.loads("".join(fragments))
                    size = 0
                    fragments.clear()
                    if not isinstance(message, dict):
                        break
                    if not authorized:
                        token = message.get("token")
                        authorized = (message.get("type") == "auth"
                                      and isinstance(token, str)
                                      and re.fullmatch(r"[A-Za-z0-9_-]{43}", token)
                                      and controller.attach(token, self.client_address[0], self.connection))
                        if not authorized:
                            self.wfile.write(protocol.send(CloseConnection(code=4001)))
                            return
                        response = {"type": "ready", "computer": socket.gethostname(),
                                    "focus": controller.focus_state()}
                    else:
                        response = controller.receive(message, self.connection)
                    deadline = monotonic() + 6
                    if not response:
                        continue
                    close_code = {"revoked": 4001, "replaced": 4002, "invalid": 1008}
                    if response["type"] in close_code:
                        self.wfile.write(protocol.send(CloseConnection(code=close_code[response["type"]])))
                        return
                    self.wfile.write(protocol.send(TextMessage(data=json.dumps(response))))
        except (OSError, ValueError, RecursionError, RemoteProtocolError, LocalProtocolError):
            pass
        finally:
            controller.detach(self.connection)


def start_server(controller):
    try:
        return LocalServer(("0.0.0.0", PORT), controller)
    except OSError as error:
        if error.errno not in (errno.EADDRINUSE, errno.EACCES, 10048, 10013):
            raise
        return LocalServer(("0.0.0.0", 0), controller)
