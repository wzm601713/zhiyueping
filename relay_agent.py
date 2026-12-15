import asyncio
from threading import Event, Lock, Thread

import aiohttp

from host import RELAY_PEER
from relay_protocol import (
    ACCOUNT_CONNECT_HEADER, HANDSHAKE_SECONDS, HEARTBEAT_SECONDS, INPUT_LIMIT, LANES,
    MEDIA_LIMIT, PUBLIC_PATH, SOCKET_TIMEOUT,
    bridge_sockets, json_object, valid_code, valid_key,
)


class RelayAgent:
    def __init__(self, controller, port, origin, key, ticket, *, device=None, account_mode=False,
                 ssl_context=None):
        self.controller = controller
        self.local = f"http://127.0.0.1:{port}"
        self.origin = origin
        self.device = device
        self.api = origin + (PUBLIC_PATH.rstrip("/") if device else "")
        self.headers = {"Authorization": f"Bearer {key}"}
        self.account_mode = bool(device and account_mode)
        if self.account_mode:
            self.headers[ACCOUNT_CONNECT_HEADER] = "1"
        self.ticket = ticket
        self.ssl_context = ssl_context
        self.state = ("connecting", "正在连接远程中继…")
        self.stopped = Event()
        self.lock = Lock()
        self.worker = None
        self.loop = None

    def start(self):
        Thread(target=self.run_thread, name="PhonePad relay", daemon=True).start()

    def run_thread(self):
        # The loopback socket can be reset by Windows when desktop sharing is stopped.
        asyncio.run(self.run(), loop_factory=asyncio.SelectorEventLoop)

    def close(self):
        self.stopped.set()
        with self.lock:
            if self.worker:
                self.loop.call_soon_threadsafe(self.worker.cancel)

    async def run(self):
        with self.lock:
            if self.stopped.is_set():
                return
            self.loop = asyncio.get_running_loop()
            self.worker = asyncio.current_task()
        try:
            timeout = aiohttp.ClientTimeout(total=None, connect=HANDSHAKE_SECONDS,
                                            sock_connect=HANDSHAKE_SECONDS)
            connector = aiohttp.TCPConnector(ssl=self.ssl_context or True)
            async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
                delay = 1
                while not self.stopped.is_set():
                    try:
                        await self.register(session)
                        delay = 1
                    except aiohttp.WSServerHandshakeError as error:
                        if error.status == 403:
                            self.state = ("unauthorized", "绑定已失效或账号被禁用，请点「登录账号」重新登录。")
                            return
                        if error.status == 409:
                            self.state = ("error", "中继已有主机在线，正在等待重连…")
                        else:
                            self.state = ("error", "中继服务未就绪，正在重连…")
                    except aiohttp.ClientConnectorCertificateError:
                        self.state = ("error", "服务器 HTTPS 证书校验失败，请检查证书和域名。")
                        return
                    except (aiohttp.ClientError, OSError, TimeoutError):
                        self.state = ("error", "暂时无法连接服务器，正在重连…")
                    await asyncio.sleep(delay)
                    delay = min(delay * 2, 15)
        except asyncio.CancelledError:
            pass
        finally:
            with self.lock:
                self.worker = None

    async def register(self, session):
        bridges = {}
        async with asyncio.timeout(HANDSHAKE_SECONDS):
            management = await session.ws_connect(
                self.api + "/agent", headers=self.headers, max_msg_size=INPUT_LIMIT,
                timeout=SOCKET_TIMEOUT, heartbeat=HEARTBEAT_SECONDS,
            )
        async with management:
            if not self.controller.relay_ready(self.ticket):
                return
            self.state = ("online", "远程中继已连接")
            try:
                async for message in management:
                    if message.type != aiohttp.WSMsgType.TEXT:
                        break
                    request = json_object(message.data)
                    request_id = request.get("id")
                    if not valid_key(request_id):
                        break
                    if request.get("type") == "pair" and valid_code(request.get("code")):
                        status, data = self.controller.pair(request["code"], RELAY_PEER, self.ticket)
                        await management.send_json({"id": request_id, "status": status, "data": data})
                    elif request.get("type") == "connect" and self.account_mode:
                        status, data = self.controller.connect_account(self.ticket)
                        await management.send_json({"id": request_id, "status": status, "data": data})
                    elif request.get("type") == "revoke":
                        self.controller.revoke(ticket=self.ticket)
                    elif (request.get("type") == "open" and request.get("lane") in LANES
                          and request_id not in bridges and len(bridges) < 8):
                        task = asyncio.create_task(self.open_bridge(session, request_id, request["lane"]))
                        bridges[request_id] = task
                        task.add_done_callback(lambda _task, key=request_id: bridges.pop(key, None))
            finally:
                self.state = ("connecting", "中继连接已中断，正在重连…")
                self.controller.relay_lost(self.ticket)
                tasks = list(bridges.values())
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

    async def open_bridge(self, session, request_id, lane):
        local = None
        try:
            async with asyncio.timeout(HANDSHAKE_SECONDS):
                local = await session.ws_connect(
                    f"{self.local}/{lane}", origin=self.local,
                    headers={"X-PhonePad-Bridge": self.ticket}, max_msg_size=MEDIA_LIMIT,
                    timeout=SOCKET_TIMEOUT,
                )
                relay = await session.ws_connect(
                    f"{self.api}/agent/bridge/{request_id}", headers=self.headers,
                    max_msg_size=INPUT_LIMIT, timeout=SOCKET_TIMEOUT, heartbeat=HEARTBEAT_SECONDS,
                )
            async with relay:
                await bridge_sockets(local, relay)
        except (aiohttp.ClientError, OSError, TimeoutError):
            pass
        finally:
            if local is not None:
                await local.close()
