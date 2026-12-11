import asyncio
import json
import re
from urllib.parse import urlsplit

import aiohttp


LANES = ("control", "screen", "audio")
PUBLIC_PATH = "/public/"
ACCOUNT_CONNECT_HEADER = "X-PhonePad-Account-Connect"
KEY_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")
CODE_PATTERN = re.compile(r"[0-9]{6}")
INPUT_LIMIT = 8192
MEDIA_LIMIT = 8 * 1024 * 1024
HANDSHAKE_SECONDS = 4
HEARTBEAT_SECONDS = 10
SOCKET_TIMEOUT = aiohttp.ClientWSTimeout(ws_close=1)


def valid_key(value):
    return isinstance(value, str) and KEY_PATTERN.fullmatch(value) is not None


def valid_code(value):
    return isinstance(value, str) and CODE_PATTERN.fullmatch(value) is not None


def https_origin(value):
    value = value.strip()
    parts = urlsplit(value)
    host = parts.hostname
    if (
        not value.startswith("https://")
        or not host
        or len(host) > 253
        or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                   for label in host.split("."))
        or any(char.isspace() for char in value)
        or "@" in parts.netloc
        or parts.path not in ("", "/")
        or "?" in value
        or "#" in value
        or parts.port == 0
    ):
        raise ValueError("请输入 HTTPS 服务器地址，例如 https://pad.example.com。")
    port = f":{parts.port}" if parts.port not in (None, 443) else ""
    return f"https://{host}{port}"


def json_object(text):
    try:
        data = json.loads(text)
    except (ValueError, TypeError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def close_code(code):
    if code in (1000, 1001, 1002, 1003, 1007, 1008, 1009, 1011, 1012, 1013, 4001, 4002):
        return code
    return 1011


async def copy_messages(source, target):
    async for message in source:
        if message.type == aiohttp.WSMsgType.TEXT:
            await target.send_str(message.data)
        elif message.type == aiohttp.WSMsgType.BINARY:
            await target.send_bytes(message.data)


async def bridge_sockets(first, second):
    tasks = [asyncio.create_task(copy_messages(first, second)),
             asyncio.create_task(copy_messages(second, first))]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    except (aiohttp.ClientError, OSError, TimeoutError):
        pass
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.gather(
            first.close(code=close_code(second.close_code)),
            second.close(code=close_code(first.close_code)),
            return_exceptions=True,
        )
