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


class Relay:
    def __init__(self, origin, host_key, access_key):
        self.origin = https_origin(origin)
        self.authority = urlsplit(self.origin).netloc
        if not valid_key(host_key) or not valid_key(access_key) or compare_digest(host_key, access_key):
            raise ValueError("Generate two distinct keys with secrets.token_urlsafe(32).")
        self.host_key = host_key
        self.access_key = access_key
        self.assets = load_assets()
        self.agent = None
        self.pair_request = None
        self.token = None
        self.bridges = {}
        self.viewers = set()

    def browser_allowed(self, request):
        return request.headers.get("Origin") == self.origin

    def agent_allowed(self, request):
        scheme, _, key = request.headers.get("Authorization", "").partition(" ")
        return ("Origin" not in request.headers and scheme == "Bearer"
                and valid_key(key) and compare_digest(key, self.host_key))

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
        body, content_type = self.assets[request.path]
        return web.Response(body=body, headers={
            "Content-Type": content_type,
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": (
                "default-src 'none'; script-src 'self'; style-src 'self'; "
                f"img-src 'self' data: blob:; connect-src 'self' wss://{self.authority}; "
                "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
            ),
        })

    async def pair(self, request):
        if not self.browser_allowed(request):
            raise web.HTTPForbidden()
        if request.content_type != "application/json":
            raise web.HTTPBadRequest()
        # Bound slow or oversized requests before touching the Windows pairing counter.
        async with asyncio.timeout(HANDSHAKE_SECONDS):
            data = json_object(await request.read())
        code, key = data.get("code"), data.get("accessKey")
        if not valid_key(key) or not compare_digest(key, self.access_key):
            return web.json_response({"error": "公网访问密钥不正确。"}, status=403)
        if not valid_code(code):
            return web.json_response({"error": "请输入电脑显示的 6 位配对码。"}, status=400)
        if self.agent is None or self.agent.closed:
            return web.json_response({"error": "电脑未连接公网中继。"}, status=503)
        if self.pair_request is not None:
            return web.json_response({"error": "正在处理配对，请稍后再试。"}, status=429)
        agent = self.agent
        request_id = token_urlsafe(32)
        result = asyncio.get_running_loop().create_future()
        self.pair_request = (request_id, result)
        try:
            async with asyncio.timeout(HANDSHAKE_SECONDS - 1):
                await agent.send_json({"type": "pair", "id": request_id, "code": code})
                status, payload = await result
            if self.agent is not agent:
                raise ConnectionError()
            if status == 200:
                self.token = payload["token"]
            return web.json_response(payload, status=status, headers={"Cache-Control": "no-store"})
        except (OSError, TimeoutError):
            return web.json_response({"error": "中继暂时无法联系电脑，请稍后重试。"}, status=503)
        finally:
            self.pair_request = None

    async def register(self, request):
        if not self.agent_allowed(request):
            raise web.HTTPForbidden()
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

    async def viewer(self, request):
        if not self.browser_allowed(request):
            raise web.HTTPForbidden()
        if len(self.viewers) >= 24:
            raise web.HTTPServiceUnavailable()
        ws = websocket(INPUT_LIMIT)
        self.viewers.add(ws)
        try:
            await ws.prepare(request)
            message = await ws.receive(timeout=HANDSHAKE_SECONDS)
            auth = json_object(message.data) if message.type == WSMsgType.TEXT else {}
            token = auth.get("token")
            agent = self.agent
            if (agent is None or agent.closed or auth.get("type") != "auth" or not valid_key(token)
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
                    await agent.send_json({"type": "open", "id": request_id, "lane": request.path[1:]})
                    remote = await bridge.ready
                    if remote is None:
                        await ws.close(code=4001)
                        return ws
                    await remote.send_json({"type": "auth", "token": token})
                await bridge_sockets(ws, remote)
            finally:
                del self.bridges[request_id]
                bridge.finished.set()
        except (OSError, TimeoutError):
            await ws.close(code=1011)
        finally:
            self.viewers.discard(ws)
        return ws

    async def attach_bridge(self, request):
        if not self.agent_allowed(request):
            raise web.HTTPForbidden()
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

    async def close_viewers(self, *, code):
        await asyncio.gather(*(ws.close(code=code) for ws in self.viewers), return_exceptions=True)

    async def shutdown(self, _app):
        await self.close_viewers(code=1001)
        if self.agent is not None:
            await self.agent.close(code=1001)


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
