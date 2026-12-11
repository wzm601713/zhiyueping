"""Single-host PhonePad relay. Run behind a dedicated HTTPS reverse proxy."""

import argparse
import asyncio
from dataclasses import dataclass, field
from hmac import compare_digest
import os
from secrets import token_urlsafe
from urllib.parse import urlsplit

from aiohttp import WSMsgType, web

from relay_protocol import (
    HANDSHAKE_SECONDS, HEARTBEAT_SECONDS, INPUT_LIMIT, LANES, MEDIA_LIMIT,
    bridge_sockets, https_origin, json_object, valid_code, valid_key,
)
from web_assets import load_assets


@dataclass
class Bridge:
    ready: asyncio.Future
    finished: asyncio.Event = field(default_factory=asyncio.Event)
    claimed: bool = False


def websocket(limit):
    return web.WebSocketResponse(autoclose=False, compress=False, max_msg_size=limit,
                                 heartbeat=HEARTBEAT_SECONDS, timeout=1)


class RelayLink:
    """One Windows host and its pair, control, screen, and audio connections."""

    def __init__(self, *, account_mode=False):
        self.agent = None
        self.account_mode = account_mode
        self.pair_request = None
        self.token = None
        self.token_owner = None
        self.bridges = {}
        self.viewers = {}

    @property
    def online(self):
        return self.agent is not None and self.agent.prepared and not self.agent.closed

    async def pair_code(self, code, *, owner=None, active=None):
        if self.account_mode:
            return web.json_response({"error": "请选择电脑后直接连接。"}, status=409)
        if not valid_code(code):
            return web.json_response({"error": "请输入电脑显示的 6 位配对码。"}, status=400)
        return await self.request_session({"type": "pair", "code": code}, owner, active)

    async def connect_account(self, owner, active):
        if not self.account_mode:
            return web.json_response({"error": "请在 Windows 上升级 PhonePad 以使用免配对码连接。"}, status=409)
        return await self.request_session({"type": "connect"}, owner, active)

    async def request_session(self, command, owner, active):
        if not self.online:
            return web.json_response({"error": "电脑未连接公网中继。"}, status=503)
        if self.pair_request is not None:
            return web.json_response({"error": "正在建立连接，请稍后再试。"}, status=429)
        agent = self.agent
        request_id = token_urlsafe(32)
        result = asyncio.get_running_loop().create_future()
        self.pair_request = (request_id, result)
        try:
            if self.account_mode:
                # A new connection from the owner replaces the previous controller.
                self.token = None
                self.token_owner = None
                await self.close_viewers(code=4002)
                if not active():
                    await self.revoke_pair()
                    return web.json_response({"error": "登录已失效，请重新登录。"}, status=401)
            async with asyncio.timeout(HANDSHAKE_SECONDS - 1):
                await agent.send_json({**command, "id": request_id})
                status, payload = await result
            if self.agent is not agent:
                raise ConnectionError()
            if active and not active():
                if status == 200:
                    await self.revoke_pair()
                return web.json_response({"error": "登录已失效，请重新登录。"}, status=401)
            if status == 200:
                self.token = payload["token"]
                self.token_owner = owner
            return web.json_response(payload, status=status, headers={"Cache-Control": "no-store"})
        except (OSError, TimeoutError):
            return web.json_response({"error": "中继暂时无法联系电脑，请稍后重试。"}, status=503)
        finally:
            self.pair_request = None

    async def register_agent(self, request):
        if self.agent is not None:
            raise web.HTTPConflict()
        ws = websocket(INPUT_LIMIT)
        if not ws.can_prepare(request).ok:
            raise web.HTTPBadRequest()
        self.agent = ws
        try:
            await ws.prepare(request)
            async for message in ws:
                if message.type != WSMsgType.TEXT:
                    break
                reply = json_object(message.data)
                pending = self.pair_request
                if pending and reply.get("id") == pending[0] and not pending[1].done():
                    status, data = reply.get("status"), reply.get("data")
                    if status == 200 and isinstance(data, dict) and valid_key(data.get("token")):
                        pending[1].set_result((200, {"token": data["token"]}))
                    elif (status in (403, 409, 429, 503) and isinstance(data, dict)
                          and isinstance(data.get("error"), str)):
                        pending[1].set_result((status, {"error": data["error"]}))
                    else:
                        break
        finally:
            self.token = None
            self.token_owner = None
            pending = self.pair_request
            if pending and not pending[1].done():
                pending[1].set_result((503, {"error": "电脑已断开公网中继。"}))
            for bridge in self.bridges.values():
                if not bridge.ready.done():
                    bridge.ready.set_result(None)
            await self.close_viewers(code=4001)
            self.agent = None
            await ws.close()
        return ws

    async def open_viewer(self, request, lane, *, owner=None, active=None, ttl=None):
        if len(self.viewers) >= 24:
            raise web.HTTPServiceUnavailable()
        ws = websocket(INPUT_LIMIT)
        self.viewers[ws] = owner
        deadline = asyncio.get_running_loop().time() + ttl if ttl is not None else None
        try:
            await ws.prepare(request)
            message = await ws.receive(timeout=HANDSHAKE_SECONDS)
            auth = json_object(message.data) if message.type == WSMsgType.TEXT else {}
            token = auth.get("token")
            agent = self.agent
            if (agent is None or agent.closed or auth.get("type") != "auth" or not valid_key(token)
                    or self.token_owner != owner or (active and not active())
                    or self.token is None or not compare_digest(token, self.token)):
                await ws.close(code=4001)
                return ws
            if len(self.bridges) >= 8:
                await ws.close(code=1013)
                return ws
            request_id = token_urlsafe(32)
            bridge = Bridge(asyncio.get_running_loop().create_future())
            self.bridges[request_id] = bridge
            try:
                async with asyncio.timeout(HANDSHAKE_SECONDS):
                    await agent.send_json({"type": "open", "id": request_id, "lane": lane})
                    remote = await bridge.ready
                    if remote is None or (active and not active()):
                        await ws.close(code=4001)
                        return ws
                    await remote.send_json({"type": "auth", "token": token})
                async with asyncio.timeout_at(deadline):
                    await bridge_sockets(ws, remote)
            finally:
                del self.bridges[request_id]
                bridge.finished.set()
        except (OSError, TimeoutError):
            await ws.close(code=1011)
        finally:
            self.viewers.pop(ws, None)
        return ws

    async def open_agent_bridge(self, request):
        bridge = self.bridges.get(request.match_info["id"])
        if (bridge is None or bridge.claimed or bridge.ready.done()
                or self.agent is None or self.agent.closed):
            raise web.HTTPNotFound()
        ws = websocket(MEDIA_LIMIT)
        bridge.claimed = True
        try:
            await ws.prepare(request)
            if not bridge.ready.done():
                bridge.ready.set_result(ws)
                await bridge.finished.wait()
        finally:
            await ws.close()
        return ws

    async def close_viewers(self, *, code, owner=None):
        await asyncio.gather(*(ws.close(code=code) for ws, session in self.viewers.items()
                               if owner is None or session == owner), return_exceptions=True)

    async def revoke_pair(self):
        self.token = None
        self.token_owner = None
        if self.agent is not None and not self.agent.closed:
            try:
                async with asyncio.timeout(HANDSHAKE_SECONDS):
                    await self.agent.send_json({"type": "revoke", "id": token_urlsafe(32)})
            except (OSError, TimeoutError):
                pass

    async def shutdown(self, _app):
        await self.close_viewers(code=1001)
        if self.agent is not None:
            await self.agent.close(code=1001)


def asset_response(asset, authority):
    body, content_type = asset
    return web.Response(body=body, headers={
        "Content-Type": content_type,
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": (
            "default-src 'none'; script-src 'self'; style-src 'self'; "
            f"img-src 'self' data: blob:; connect-src 'self' wss://{authority}; "
            "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        ),
    })


def agent_key(request):
    scheme, _, key = request.headers.get("Authorization", "").partition(" ")
    return key if "Origin" not in request.headers and scheme == "Bearer" and valid_key(key) else None


async def read_json(request):
    if request.content_type != "application/json":
        raise web.HTTPBadRequest()
    async with asyncio.timeout(HANDSHAKE_SECONDS):
        return json_object(await request.read())


class Relay(RelayLink):
    def __init__(self, origin, host_key, access_key):
        super().__init__()
        self.origin = https_origin(origin)
        self.authority = urlsplit(self.origin).netloc
        if not valid_key(host_key) or not valid_key(access_key) or compare_digest(host_key, access_key):
            raise ValueError("Generate two distinct keys with secrets.token_urlsafe(32).")
        self.host_key = host_key
        self.access_key = access_key
        self.assets = load_assets()

    def check_browser(self, request):
        if request.headers.get("Origin") != self.origin:
            raise web.HTTPForbidden()

    def check_agent(self, request):
        key = agent_key(request)
        if not key or not compare_digest(key, self.host_key):
            raise web.HTTPForbidden()

    def add_routes(self, app):
        for path in self.assets:
            app.router.add_get(path, self.asset)
        app.router.add_get("/favicon.ico", empty_icon)
        app.router.add_post("/pair", self.pair)
        app.router.add_get("/agent", self.register)
        app.router.add_get("/agent/bridge/{id}", self.attach_bridge)
        for lane in LANES:
            app.router.add_get(f"/{lane}", self.viewer)

    async def asset(self, request):
        return asset_response(self.assets[request.path], self.authority)

    async def pair(self, request):
        self.check_browser(request)
        data = await read_json(request)
        key = data.get("accessKey")
        if not valid_key(key) or not compare_digest(key, self.access_key):
            return web.json_response({"error": "公网访问密钥不正确。"}, status=403)
        return await self.pair_code(data.get("code"))

    async def register(self, request):
        self.check_agent(request)
        return await self.register_agent(request)

    async def attach_bridge(self, request):
        self.check_agent(request)
        return await self.open_agent_bridge(request)

    async def viewer(self, request):
        self.check_browser(request)
        return await self.open_viewer(request, request.path[1:])


async def empty_icon(_request):
    return web.Response(status=204)


def create_app(origin, host_key, access_key):
    relay = Relay(origin, host_key, access_key)

    @web.middleware
    async def require_https(request, handler):
        if (request.host != relay.authority
                or not (request.secure or request.headers.get("X-Forwarded-Proto") == "https")):
            raise web.HTTPForbidden()
        try:
            return await handler(request)
        except TimeoutError:
            raise web.HTTPGatewayTimeout() from None

    app = web.Application(client_max_size=512, middlewares=[require_https])
    relay.add_routes(app)
    app.on_shutdown.append(relay.shutdown)
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--listen", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    options = parser.parse_args()
    try:
        app = create_app(os.environ["PHONEPAD_ORIGIN"], os.environ["PHONEPAD_HOST_KEY"],
                         os.environ["PHONEPAD_ACCESS_KEY"])
    except (KeyError, ValueError) as error:
        parser.error(f"Check the relay environment. {error}")
    web.run_app(app, host=options.listen, port=options.port, access_log=None, shutdown_timeout=5)


if __name__ == "__main__":
    main()
