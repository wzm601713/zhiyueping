"""Exercise two isolated Windows hosts, locally over TLS or through a deployed relay."""

import argparse
import asyncio
from pathlib import Path
from secrets import token_hex, token_urlsafe
from socket import socket
import ssl
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import sleep
from unittest.mock import patch

import aiohttp
from aiohttp import web, WSMsgType
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from host import Controller, LocalServer
from multi_relay import create_app
from relay_agent import RelayAgent


KEYBOARD = "PhonePad multi-user"
PCM = b"\x04\x08\x00\x08" * 960


class Recorder:
    def __init__(self):
        self.events = []

    def move(self, x, y):
        self.events.append(("move", x, y))

    def move_absolute(self, x, y, width, height):
        self.events.append(("position", x, y, width, height))

    def type_text(self, text, backspaces, key):
        self.events.append(("text", text, backspaces, key))
        return "sent"


class Audio:
    rate = 48000
    channels = 2

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def read(self):
        sleep(.02)
        return PCM


class Host:
    def __init__(self, origin, device, key, trust, *, account_mode=False):
        self.mouse = Recorder()
        self.controller = Controller(self.mouse)
        self.server = LocalServer(("127.0.0.1", 0), self.controller)
        Thread(target=self.server.serve_forever, kwargs={"poll_interval": .05}, daemon=True).start()
        ticket = token_urlsafe(32)
        self.controller.set_transport(ticket, account_mode=account_mode)
        self.account_mode = account_mode
        self.agent = RelayAgent(self.controller, self.server.server_port, origin, key, ticket,
                                device=device, account_mode=account_mode, ssl_context=trust)
        self.agent.start()

    @property
    def code(self):
        return self.controller.snapshot()[1]

    async def online(self):
        async with asyncio.timeout(10):
            while self.agent.state[0] != "online":
                if self.agent.state[0] == "error":
                    raise AssertionError(self.agent.state)
                await asyncio.sleep(.03)
        if self.account_mode:
            assert self.controller.screen_shared() and self.code == ""
        else:
            self.controller.set_screen_share(True)

    def close(self):
        self.controller.revoke(closing=True)
        self.agent.close()
        self.server.shutdown()
        self.server.server_close()


class Browser:
    def __init__(self, origin, session):
        self.origin = origin
        self.base = origin + "/public/"
        self.session = session

    async def request(self, method, path, expected, data=None, *, browser=True):
        headers = {"Origin": self.origin} if browser else {}
        async with self.session.request(method, self.base + path, json=data, headers=headers) as r:
            assert r.status == expected, (method, path, r.status, expected)
            return await r.json() if r.content_type == "application/json" else await r.read()

    async def lane(self, device, lane, token):
        ws = await self.session.ws_connect(self.base + f"device/{device}/{lane}", origin=self.origin)
        await ws.send_json({"type": "auth", "token": token})
        return ws


async def stream_message(socket_ws):
    return await socket_ws.receive(timeout=6)


async def expect_close(socket_ws, code=4001):
    message = await stream_message(socket_ws)
    assert message.type == WSMsgType.CLOSE and message.data == code, message


async def simultaneous_control(first, second):
    async def exercise(ws, offset):
        assert (await ws.receive_json(timeout=6))["screen"]
        await ws.send_json({"type": "input", "actions": [["move", offset, -offset]]})
        await ws.send_json({"type": "text", "id": 1, "text": f"{KEYBOARD} {offset}"})
        assert (await ws.receive_json(timeout=6))["status"] == "sent"
    await asyncio.gather(exercise(first, 11), exercise(second, 22))


async def check(origin, trust, run_id, account_mode=False, admin_password=None):
    hosts = []
    browsers = []
    sockets = []
    try:
        for _ in range(3):
            session = aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=trust or True),
                                            cookie_jar=aiohttp.CookieJar(unsafe=True),
                                            timeout=aiohttp.ClientTimeout(total=9))
            browsers.append(Browser(origin, session))
        a, b, guest = browsers
        user_a, user_b = ({"username": f"pp_{run_id}_{suffix}", "password": token_urlsafe(6)}
                          for suffix in ("a", "b"))
        page = await guest.request("GET", "", 200)
        assert b'id="account-form"' in page and b'minlength="8"' in page
        await guest.request("GET", "session", 401)
        await guest.request("POST", "register", 400, {**user_a, "password": user_a["password"][:7]})
        await asyncio.gather(a.request("POST", "register", 200, user_a),
                             b.request("POST", "register", 200, user_b))
        assert (await a.request("GET", "session", 200))["username"] == user_a["username"]
        assert (await b.request("GET", "session", 200))["username"] == user_b["username"]
        device_a, device_b = await asyncio.gather(
            guest.request("POST", "agent/bind", 200, {**user_a, "name": "Test PC A"}, browser=False),
            guest.request("POST", "agent/bind", 200, {**user_b, "name": "Test PC B"}, browser=False),
        )
        id_a, id_b = device_a["device"], device_b["device"]
        assert id_a != id_b
        if trust is not None:
            path = f"device/{id_a}"
            await guest.request("PATCH", path, 401, {"name": "No session"})
            await b.request("PATCH", path, 404, {"name": "Not mine"})
            await a.request("PATCH", path, 403, {"name": "No origin"}, browser=False)
            await a.request("PATCH", path, 400, {"name": "  "})
            await a.request("PATCH", path, 400, {"name": "x" * 65})
            await a.request("PATCH", path, 200, {"name": "  书房电脑  "})
            device_a = await guest.request("POST", "agent/bind", 200, {
                **user_a, "name": "Test PC A", "device": id_a,
            }, browser=False)
            assert (await a.request("GET", "session", 200))["devices"][0]["name"] == "书房电脑"
        await guest.request("POST", "agent/bind", 404, {**user_b, "name": "Test PC B",
                                                        "device": id_a}, browser=False)
        host_a, host_b = [Host(origin, item["device"], item["key"], trust, account_mode=account_mode)
                          for item in (device_a, device_b)]
        hosts.extend((host_a, host_b))
        await asyncio.gather(host_a.online(), host_b.online())
        for browser, device in ((a, id_a), (b, id_b)):
            assert [(row["id"], row["online"], row["accountConnect"]) for row in
                    (await browser.request("GET", "session", 200))["devices"]] == [(device, True, account_mode)]
        route = "connect" if account_mode else "pair"
        target_a, target_b = {"device": id_a}, {"device": id_b}
        if not account_mode:
            target_a["code"] = host_a.code
            target_b["code"] = host_b.code
            await a.request("POST", "connect", 409, {"device": id_a})
        else:
            await a.request("POST", "pair", 409, {"device": id_a, "code": "000000"})
        await guest.request("POST", route, 401, target_a)
        await a.request("POST", route, 404, target_b)
        await b.request("POST", route, 404, target_a)
        await a.request("DELETE", f"device/{id_b}", 404)
        await b.request("DELETE", f"device/{id_a}", 404)
        token_a, token_b = await asyncio.gather(
            a.request("POST", route, 200, target_a),
            b.request("POST", route, 200, target_b),
        )
        try:
            foreign = await a.lane(id_b, "control", token_b["token"])
        except aiohttp.WSServerHandshakeError as rejection:
            assert rejection.status == 404
        else:
            await foreign.close()
            raise AssertionError("Foreign device accepted a control WebSocket")

        bad = await a.lane(id_a, "control", token_b["token"])
        sockets.append(bad)
        await expect_close(bad)
        await guest.request("POST", "login", 200, user_a)
        borrowed = await guest.lane(id_a, "control", token_a["token"])
        sockets.append(borrowed)
        await expect_close(borrowed)

        control_a, control_b = await asyncio.gather(
            a.lane(id_a, "control", token_a["token"]), b.lane(id_b, "control", token_b["token"]),
        )
        sockets.extend((control_a, control_b))
        await simultaneous_control(control_a, control_b)
        for host, offset in ((host_a, 11), (host_b, 22)):
            assert host.mouse.events == [("move", offset, -offset), ("text", f"{KEYBOARD} {offset}", 0, None)]
        async def media(browser, device, token):
            screen = await browser.lane(device, "screen", token)
            sockets.append(screen)
            assert (await screen.receive_json(timeout=6))["type"] == "screen-ready"
            await screen.send_json({"type": "frame"})
            assert (await stream_message(screen)).data.startswith(b"\xff\xd8")
            audio = await browser.lane(device, "audio", token)
            sockets.append(audio)
            assert (await audio.receive_json(timeout=6))["type"] == "audio-ready"
            assert (await stream_message(audio)).data == PCM
        await asyncio.gather(media(a, id_a, token_a["token"]), media(b, id_b, token_b["token"]))
        if admin_password:
            await a.request("GET", "admin/users", 401)
            await guest.request("POST", "admin/login", 401, {"key": token_urlsafe(32)})
            admin = {"username": "admin", "password": admin_password}
            await guest.request("POST", "admin/login", 401, user_a)
            await guest.request("POST", "admin/login", 200, admin)
            await guest.request("POST", "admin/registration", 200, {"enabled": False})
            assert not (await a.request("GET", "registration", 200))["registration"]
            await a.request("POST", "register", 403, user_a)
            await guest.request("POST", "admin/registration", 200, {"enabled": True})
            rows = await guest.request("GET", "admin/users?q=" + user_a["username"].upper(), 200)
            assert rows["total"] == 1 and rows["registration"]
            row = rows["users"][0]
            assert row["created"] and row["devices"] == 1
            await guest.request("POST", "admin/user", 200, {"id": row["id"], "disabled": True})
            assert (await stream_message(control_a)).type == WSMsgType.CLOSE
            await a.request("GET", "session", 401)
            await a.request("POST", "login", 403, user_a)
            await a.request("POST", "agent/bind", 403, {**user_a, "name": "Test"}, browser=False)
            await control_b.send_json({"type": "ping"})
            assert (await control_b.receive_json(timeout=6))["type"] == "pong"
            await guest.request("POST", "admin/user", 200, {"id": row["id"], "disabled": False})
            await a.request("POST", "login", 200, user_a)
            reset = {"id": row["id"], "password": token_urlsafe(12), "current": admin_password}
            await a.request("POST", "admin/reset-password", 401, reset)
            await guest.request("POST", "admin/reset-password", 403, {**reset, "current": "bad-password"})
            await guest.request("POST", "admin/reset-password", 200, reset)
            await a.request("GET", "session", 401)
            await a.request("POST", "login", 401, user_a)
            user_a["password"] = reset["password"]
            await a.request("POST", "login", 200, user_a)
            assert not (await a.request("GET", "session", 200))["devices"][0]["online"]
            await a.request("POST", "agent/bind", 200, {**user_a, "name": "PC", "device": id_a}, browser=False)
            await control_b.send_json({"type": "ping"})
            assert (await control_b.receive_json(timeout=6))["type"] == "pong"
            await a.request("POST", "admin/login", 200, admin)
            change = {"current": admin_password, "password": token_urlsafe(12)}
            await guest.request("POST", "admin/password", 400, {**change, "password": "short"})
            await guest.request("POST", "admin/password", 200, change)
            await a.request("GET", "admin/users", 401)
            await guest.request("GET", "admin/users", 401)
            await guest.request("POST", "admin/login", 401, admin)
            await guest.request("POST", "admin/login", 200, {**admin, "password": change["password"]})
            await guest.request("POST", "admin/logout", 200)
            await guest.request("GET", "admin/users", 401)
            print("Admin authorization, search, registration, revocation, isolation and restoration passed")
            return
        if account_mode:
            replacement = await guest.request("POST", "connect", 200, target_a)
            replaced = await stream_message(control_a)
            assert replaced.type == WSMsgType.CLOSE and replaced.data == 4002
            latest = await guest.lane(id_a, "control", replacement["token"])
            sockets.append(latest)
            assert (await latest.receive_json(timeout=6))["screen"]
        await a.request("POST", "logout", 200)
        if account_mode:
            await latest.send_json({"type": "ping"})
            assert (await latest.receive_json(timeout=6))["type"] == "pong"
        else:
            await expect_close(control_a)
        await a.request("GET", "session", 401)
        await control_b.send_json({"type": "ping"})
        assert (await control_b.receive_json(timeout=6))["type"] == "pong"
        await guest.request("DELETE", f"device/{id_a}", 200)
        async with asyncio.timeout(6):
            while host_a.controller.screen_shared():
                await asyncio.sleep(.05)
        assert (await b.request("GET", "session", 200))["devices"][0]["online"]
        await control_b.send_json({"type": "ping"})
        assert (await control_b.receive_json(timeout=6))["type"] == "pong"
        flow = "code-free connection and automatic screen sharing" if account_mode else "code pairing"
        print(f"Two-account isolation passed on {origin}: listings, binding, {flow}, WSS input, screen, "
              f"audio, logout and unbinding. Run ID {run_id}.")
    finally:
        await asyncio.gather(*(ws.close() for ws in sockets), return_exceptions=True)
        for host in hosts:
            await asyncio.to_thread(host.close)
        await asyncio.gather(*(item.session.close() for item in browsers))


async def run(args):
    if args.origin:
        await check(args.origin.rstrip("/"), None, args.run_id, args.account_connect)
        return
    trust = ssl.create_default_context(cafile=args.cert)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(args.cert, args.key)
    with TemporaryDirectory() as temp, socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        origin = f"https://127.0.0.1:{listener.getsockname()[1]}"
        admin_password = token_urlsafe(32) if args.admin else None
        if admin_password:
            from relay_accounts import Accounts, password_hash
            db = Accounts(Path(temp) / "accounts.sqlite3")
            db.set_admin("admin", bytes(16), password_hash(admin_password.encode(), bytes(16)))
            db.close()
        runner = web.AppRunner(create_app(origin, Path(temp) / "accounts.sqlite3"), access_log=None)
        await runner.setup()
        try:
            await web.SockSite(runner, listener, ssl_context=tls).start()
            await check(origin, trust, args.run_id, args.account_connect, admin_password)
        finally:
            await runner.cleanup()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--admin", action="store_true", help="Test administration on a temporary local relay")
    parser.add_argument("--origin")
    parser.add_argument("--account-connect", action="store_true")
    parser.add_argument("--cert")
    parser.add_argument("--key")
    parser.add_argument("--run-id", default=token_hex(5))
    options = parser.parse_args()
    if options.admin and options.origin:
        parser.error("--admin requires a local relay")
    if not options.origin and not (options.cert and options.key):
        parser.error("--origin or both --cert and --key are required")
    with patch("host.WasapiLoopback", Audio), patch(
        "screen_capture.ImageGrab.grab", lambda **_: Image.new("RGB", (1280, 720), "#276a57")
    ):
        asyncio.run(run(options), loop_factory=asyncio.SelectorEventLoop)
