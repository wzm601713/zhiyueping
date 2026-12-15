"""Account-scoped PhonePad relay for an HTTPS reverse proxy."""

import argparse
import json
import asyncio
from collections import OrderedDict
import os
from pathlib import Path
from secrets import token_bytes, token_urlsafe
from time import monotonic, time
from urllib.parse import urlsplit

from aiohttp import web

from relay_accounts import (
    Accounts, MIN_PASSWORD_LENGTH, SESSION_SECONDS, password_bytes, password_hash, token_hash,
    username, valid_device, verify_password,
)
from relay_protocol import ACCOUNT_CONNECT_HEADER, LANES, PUBLIC_PATH, https_origin, valid_key
from relay_server import RelayLink, agent_key, asset_response, read_json
from web_assets import load_assets


COOKIE = "__Secure-phonepad-session"
ADMIN_COOKIE = "__Secure-zhiyue-admin"
ADMIN_PATH = PUBLIC_PATH + "admin/"


def error(text, status):
    return web.json_response({"error": text}, status=status)


class Attempts:
    def __init__(self):
        self.entries = OrderedDict()

    def allow(self, key, limit):
        now = monotonic()
        while self.entries and next(iter(self.entries.values()))[0] <= now:
            self.entries.popitem(last=False)
        entry = self.entries.get(key)
        if entry:
            expires, count = entry
            if count >= limit:
                return False
            self.entries[key] = expires, count + 1
        else:
            if len(self.entries) >= 8192:
                return False
            self.entries[key] = now + 300, 1
        return True


class MultiRelay:
    def __init__(self, origin, database):
        self.origin = https_origin(origin)
        self.authority = urlsplit(self.origin).netloc
        self.db = Accounts(database)
        self.assets = load_assets()
        self.links = {}
        self.attempts = Attempts()
        self.hash_slots = asyncio.Semaphore(3)
        self.admin_sessions = {}
        self.updates = Path(os.environ.get("PHONEPAD_UPDATES", "/var/www/example-updates"))
        for name, mime in (("index.html", "text/html"), ("admin.js", "text/javascript"), ("admin.css", "text/css")):
            path = Path(__file__).with_name("admin") / name
            self.assets["/admin/" + ("" if name == "index.html" else name)] = (path.read_bytes(), mime + "; charset=utf-8")

    def admin(self, request):
        if request.method != "GET":
            self.browser(request)
        value = request.cookies.get(ADMIN_COOKIE)
        tag = token_hash(value) if valid_key(value) else None
        if self.admin_sessions.get(tag, 0) <= monotonic():
            raise web.HTTPUnauthorized()
        return tag

    async def admin_login(self, request):
        self.browser(request)
        peer = (request.headers.get("X-Real-IP") or request.remote or "")[:64]
        if not self.attempts.allow(("admin", peer), 10):
            return error("尝试过多，请稍后重试。", 429)
        data = await read_json(request)
        name, secret = username(data.get("username")), password_bytes(data.get("password"))
        row = self.db.administrator()
        if self.hash_slots.locked():
            return error("服务器繁忙，请稍后重试。", 429)
        async with self.hash_slots:
            valid = await asyncio.to_thread(verify_password, secret or b"", row)
        if not valid or name != row["name"] or row != self.db.administrator():
            return error("管理员账号或密码不正确。", 401)
        now = monotonic()
        self.admin_sessions = {tag: expiry for tag, expiry in self.admin_sessions.items() if expiry > now}
        value = token_urlsafe(32)
        self.admin_sessions[token_hash(value)] = now + 3600
        response = web.json_response({})
        response.set_cookie(ADMIN_COOKIE, value, max_age=3600, secure=True, httponly=True,
                            samesite="Strict", path=ADMIN_PATH)
        return response

    async def change_password(self, request):
        tag = self.admin(request)
        data = await read_json(request)
        current = password_bytes(data.get("current"))
        new = password_bytes(data.get("password"))
        own = request.path == ADMIN_PATH + "password"
        owner = data.get("id")
        if not own and (type(owner) is not int or not 0 < owner < 2**63):
            raise web.HTTPBadRequest()
        if not new or (own and current == new):
            return error("新密码需为 8–128 个字符，且不能与当前管理员密码相同。", 400)
        if self.hash_slots.locked() or not self.attempts.allow(("confirm", tag), 15):
            return error("请求过多，请稍后重试。", 429)
        admin = self.db.administrator()
        salt = token_bytes(16)
        async with self.hash_slots:
            if not current or not await asyncio.to_thread(verify_password, current, admin):
                return error("当前管理员密码不正确。", 403)
            if current == new:
                return error("不能使用管理员密码作为用户密码。", 400)
            digest = await asyncio.to_thread(password_hash, new, salt)
        self.admin(request)
        if own:
            self.db.set_admin(admin["name"], salt, digest)
            response = await self.admin_logout(request)
            self.admin_sessions.clear()
            return response
        if not self.db.reset_password(owner, salt, digest):
            return error("找不到该用户。", 404)
        await asyncio.gather(*(self.stop_link(row["id"]) for row in self.db.devices(owner)))
        return web.json_response({})

    async def download(self, request):
        bundle = os.environ.get("PHONEPAD_BUNDLE")
        if bundle:
            if not Path(bundle).is_file():
                return error("请在服务器上运行部署脚本生成客户端。", 503)
            return web.FileResponse(bundle, headers={
                "Content-Type": "application/zip",
                "Content-Disposition": "attachment; filename=Zhiyueping-Windows.zip",
            })
        try:
            manifest = json.loads((self.updates / "latest.json").read_text())
            version = int(manifest["version"])
            binary = self.updates / f"PhonePad-v{version}.exe"
            if binary.stat().st_size != manifest["size"]:
                raise ValueError
        except (OSError, KeyError, ValueError, TypeError):
            return error("安装包暂不可用，请稍后再试。", 503)
        return web.FileResponse(binary, headers={
            "Content-Type": "application/octet-stream",
            "Content-Disposition": "attachment; filename=Zhiyueping.exe; filename*=UTF-8''%E6%8C%87%E8%B7%83%E5%B1%8F.exe",
        })

    async def admin_logout(self, request):
        self.admin_sessions.pop(self.admin(request), None)
        response = web.json_response({})
        response.set_cookie(ADMIN_COOKIE, "", max_age=0, secure=True, httponly=True, path=ADMIN_PATH)
        return response

    async def admin_users(self, request):
        self.admin(request)
        query = request.query.get("q", "").strip().lower()
        page = request.query.get("page", "1")
        if len(query) > 32 or not page.isascii() or not page.isdigit() or len(page) > 7 or int(page) < 1:
            raise web.HTTPBadRequest()
        return web.json_response(self.db.list_users(query, int(page)))

    async def registration_status(self, request):
        return web.json_response({"registration": self.db.registration_open()})

    async def change_registration(self, request):
        self.admin(request)
        enabled = (await read_json(request)).get("enabled")
        if type(enabled) is not bool:
            raise web.HTTPBadRequest()
        self.admin(request)
        self.db.set_registration(enabled)
        return await self.registration_status(request)

    async def change_user(self, request):
        self.admin(request)
        data = await read_json(request)
        owner, disabled = data.get("id"), data.get("disabled")
        if type(owner) is not int or not 0 < owner < 2**63 or type(disabled) is not bool:
            raise web.HTTPBadRequest()
        self.admin(request)
        if not self.db.set_disabled(owner, disabled):
            return error("找不到该用户。", 404)
        if disabled:
            await asyncio.gather(*(self.stop_link(row["id"]) for row in self.db.devices(owner)))
        return web.json_response({"disabled": disabled})

    def browser(self, request):
        if request.headers.get("Origin") != self.origin:
            raise web.HTTPForbidden()

    def login(self, request):
        cookie = request.cookies.get(COOKIE)
        return self.db.session(token_hash(cookie)) if valid_key(cookie) else None

    def body_credentials(self, data, request, *, registering=False):
        name, secret = username(data.get("username")), password_bytes(data.get("password"))
        if not name or not secret:
            return error(f"账号使用 3–32 位字母、数字或下划线，密码至少 {MIN_PASSWORD_LENGTH} 个字符。", 400)
        # The configured reverse proxy overwrites X-Real-IP, and this app listens on loopback.
        peer = (request.headers.get("X-Real-IP") or request.remote or "")[:64]
        kind = "register" if registering else "login"
        if (self.hash_slots.locked() or not self.attempts.allow((kind, peer), 15 if registering else 60)
                or (not registering and not self.attempts.allow(("account", name), 18))):
            return error("请求过多，请稍后再试。", 429)
        return name, secret

    async def authenticate(self, request, data):
        credentials = self.body_credentials(data, request)
        if isinstance(credentials, web.Response):
            return credentials
        name, secret = credentials
        row = self.db.find_user(name)
        async with self.hash_slots:
            matches = await asyncio.to_thread(verify_password, secret, row)
        if not matches or row != self.db.find_user(name):
            return error("账号或密码不正确。", 401)
        if not self.db.enabled(row["id"]):
            return error("账号已被禁用，请联系管理员。", 403)
        return row["id"], name

    def signed_in(self, owner, name):
        if not self.db.enabled(owner):
            return error("账号已被禁用，请联系管理员。", 403)
        response = web.json_response({"username": name})
        response.set_cookie(COOKIE, self.db.new_session(owner), max_age=SESSION_SECONDS,
                            path=PUBLIC_PATH, secure=True, httponly=True, samesite="Strict")
        return response

    async def register_user(self, request):
        self.browser(request)
        if not self.db.registration_open():
            return error("管理员已暂停注册。", 403)
        credentials = self.body_credentials(await read_json(request), request, registering=True)
        if isinstance(credentials, web.Response):
            return credentials
        name, secret = credentials
        salt = token_bytes(16)
        async with self.hash_slots:
            hashed = await asyncio.to_thread(password_hash, secret, salt)
        if not self.db.registration_open():
            return error("管理员已暂停注册。", 403)
        owner = self.db.create_user(name, salt, hashed)
        if owner is None:
            return error("此账号已被使用，请登录或换一个账号。", 409)
        await self.revoke_browser(self.login(request))
        if self.db.find_user(name)["password"] != hashed:
            return error("密码已变更，请重新登录。", 401)
        return self.signed_in(owner, name)

    async def login_user(self, request):
        self.browser(request)
        identity = await self.authenticate(request, await read_json(request))
        if isinstance(identity, web.Response):
            return identity
        verified = self.db.find_user(identity[1])
        await self.revoke_browser(self.login(request))
        if self.db.find_user(identity[1]) != verified:
            return error("密码已变更，请重新登录。", 401)
        return self.signed_in(*identity)

    async def revoke_browser(self, login):
        if login is None:
            return
        self.db.logout(login.tag)
        for device in self.db.devices(login.owner):
            link = self.links.get(device["id"])
            if link:
                if link.token_owner == login.tag:
                    await link.revoke_pair()
                await link.close_viewers(code=4001, owner=login.tag)

    async def logout_user(self, request):
        self.browser(request)
        await self.revoke_browser(self.login(request))
        response = web.json_response({})
        response.set_cookie(COOKIE, "", max_age=0, path=PUBLIC_PATH, secure=True,
                            httponly=True, samesite="Strict")
        return response

    async def session(self, request):
        login = self.login(request)
        if login is None:
            return error("请先登录。", 401)
        devices = []
        for row in self.db.devices(login.owner):
            link = self.links.get(row["id"])
            devices.append({"id": row["id"], "name": row["name"], "online": bool(link and link.online),
                            "accountConnect": bool(link and link.account_mode)})
        return web.json_response({"username": login.name, "devices": devices})

    async def bind_device(self, request):
        if "Origin" in request.headers:
            raise web.HTTPForbidden()
        data = await read_json(request)
        name, old = data.get("name"), data.get("device")
        if (not isinstance(name, str) or not 1 <= len(name.strip()) <= 64
                or not name.isprintable() or (old is not None and not valid_device(old))):
            return error("电脑名称或绑定信息无效。", 400)
        identity = await self.authenticate(request, data)
        if isinstance(identity, web.Response):
            return identity
        owner, username_value = identity
        if old is not None and not self.db.owns(owner, old):
            raise web.HTTPNotFound()
        bound = self.db.bind(owner, name.strip(), old)
        if bound is None:
            return error("已达到设备上限，请在网页解绑不用的电脑。", 409)
        device, secret = bound
        await self.stop_link(device)
        return web.json_response({"device": device, "key": secret, "username": username_value})

    async def stop_link(self, device):
        link = self.links.get(device)
        if link:
            await link.close_viewers(code=4001)
            if link.agent is not None:
                await link.agent.close(code=4001)

    async def rename_device(self, request):
        self.browser(request)
        device = request.match_info["device"]
        name = (await read_json(request)).get("name")
        login = self.authorize_device(request, device)
        if (not isinstance(name, str) or not name.isprintable() or not 1 <= len(name.strip()) <= 64):
            return error("请输入 1–64 个可显示的字符。", 400)
        if not self.db.rename_device(login.owner, device, name.strip()):
            raise web.HTTPNotFound()
        return web.json_response({"name": name.strip()})

    async def remove_device(self, request):
        self.browser(request)
        login = self.login(request)
        if login is None:
            return error("请先登录。", 401)
        device = request.match_info["device"]
        if not self.db.remove_device(login.owner, device):
            raise web.HTTPNotFound()
        await self.stop_link(device)
        return web.json_response({})

    def authorize_device(self, request, device):
        self.browser(request)
        login = self.login(request)
        if login is None:
            raise web.HTTPUnauthorized()
        if not valid_device(device) or not self.db.owns(login.owner, device):
            raise web.HTTPNotFound()
        return login

    def still_authorized(self, login, device):
        return self.db.session(login.tag) is not None and self.db.owns(login.owner, device)

    async def pair(self, request):
        self.browser(request)
        data = await read_json(request)
        device = data.get("device")
        login = self.authorize_device(request, device)
        link = self.links.get(device)
        if link is None:
            return error("电脑离线，请在电脑端打开远程连接。", 503)
        return await link.pair_code(data.get("code"), owner=login.tag,
                                    active=lambda: self.still_authorized(login, device))

    async def connect(self, request):
        self.browser(request)
        device = (await read_json(request)).get("device")
        login = self.authorize_device(request, device)
        link = self.links.get(device)
        if link is None:
            return error("电脑离线，请在电脑端打开远程连接。", 503)
        return await link.connect_account(login.tag, lambda: self.still_authorized(login, device))

    async def viewer(self, request):
        device, lane = request.match_info["device"], request.match_info["lane"]
        login = self.authorize_device(request, device)
        link = self.links.get(device)
        if lane not in LANES or link is None:
            raise web.HTTPNotFound()
        return await link.open_viewer(request, lane, owner=login.tag,
                                     active=lambda: self.still_authorized(login, device),
                                     ttl=max(0, login.expires - time()))

    def agent_device(self, request):
        key = agent_key(request)
        device = self.db.device_for_key(key) if key else None
        if device is None:
            raise web.HTTPForbidden()
        return device

    async def register_agent(self, request):
        device = self.agent_device(request)
        if device in self.links:
            raise web.HTTPConflict()
        link = RelayLink(account_mode=request.headers.get(ACCOUNT_CONNECT_HEADER) == "1")
        self.links[device] = link
        try:
            return await link.register_agent(request)
        finally:
            self.links.pop(device, None)

    async def bridge(self, request):
        device = self.agent_device(request)
        link = self.links.get(device)
        if link is None:
            raise web.HTTPNotFound()
        return await link.open_agent_bridge(request)

    async def asset(self, request):
        return asset_response(self.assets[request.path[len(PUBLIC_PATH) - 1:]], self.authority)

    async def shutdown(self, app):
        await asyncio.gather(*(link.shutdown(app) for link in tuple(self.links.values())))

    async def cleanup(self, _app):
        self.db.close()


def create_app(origin, database):
    relay = MultiRelay(origin, database)

    @web.middleware
    async def security(request, handler):
        if (request.host != relay.authority
                or not (request.secure or request.headers.get("X-Forwarded-Proto") == "https")):
            raise web.HTTPForbidden()
        try:
            response = await handler(request)
        except web.HTTPException as failure:
            if not request.path.startswith(PUBLIC_PATH) or request.method in ("HEAD", "GET"):
                raise
            response = error({400: "请求格式不正确。", 401: "请先登录。", 403: "此请求未获授权。",
                              404: "找不到此设备。"}.get(failure.status, "请求失败，请重试。"), failure.status)
        except TimeoutError:
            response = error("请求超时，请重试。", 504)
        if not response.prepared:
            response.headers["Cache-Control"] = "no-store"
        return response

    app = web.Application(client_max_size=2048, middlewares=[security])
    prefix = PUBLIC_PATH.rstrip("/")
    for path in relay.assets:
        app.router.add_get(prefix + path, relay.asset)
    app.router.add_get(prefix + "/session", relay.session)
    app.router.add_get(prefix + "/registration", relay.registration_status)
    app.router.add_get(prefix + "/download", relay.download)
    app.router.add_post(ADMIN_PATH + "password", relay.change_password)
    app.router.add_post(ADMIN_PATH + "reset-password", relay.change_password)
    app.router.add_post(ADMIN_PATH + "login", relay.admin_login)
    app.router.add_post(ADMIN_PATH + "logout", relay.admin_logout)
    app.router.add_get(ADMIN_PATH + "users", relay.admin_users)
    app.router.add_post(ADMIN_PATH + "registration", relay.change_registration)
    app.router.add_post(ADMIN_PATH + "user", relay.change_user)
    app.router.add_post(prefix + "/register", relay.register_user)
    app.router.add_post(prefix + "/login", relay.login_user)
    app.router.add_post(prefix + "/logout", relay.logout_user)
    app.router.add_post(prefix + "/pair", relay.pair)
    app.router.add_post(prefix + "/connect", relay.connect)
    app.router.add_post(prefix + "/agent/bind", relay.bind_device)
    app.router.add_get(prefix + "/agent", relay.register_agent)
    app.router.add_get(prefix + "/agent/bridge/{id}", relay.bridge)
    app.router.add_get(prefix + "/device/{device}/{lane}", relay.viewer)
    app.router.add_patch(prefix + "/device/{device}", relay.rename_device)
    app.router.add_delete(prefix + "/device/{device}", relay.remove_device)
    app.on_shutdown.append(relay.shutdown)
    app.on_cleanup.append(relay.cleanup)
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--listen", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    options = parser.parse_args()
    try:
        database = Path(os.environ.get("PHONEPAD_DB", "phonepad.sqlite3"))
        app = create_app(os.environ["PHONEPAD_ORIGIN"], database)
    except (KeyError, ValueError) as failure:
        parser.error(f"Check the relay environment. {failure}")
    web.run_app(app, host=options.listen, port=options.port, access_log=None, shutdown_timeout=5)


if __name__ == "__main__":
    main()
