import ctypes
from ctypes import wintypes
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

import aiohttp

from relay_protocol import PUBLIC_PATH, https_origin, json_object, valid_key


class DataBlob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def dpapi(data, operation):
    crypt = getattr(ctypes.WinDLL("crypt32", use_last_error=True), operation)
    crypt.argtypes = (ctypes.POINTER(DataBlob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                      ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DataBlob))
    crypt.restype = wintypes.BOOL
    free = ctypes.WinDLL("kernel32").LocalFree
    free.argtypes = (ctypes.c_void_p,)
    free.restype = ctypes.c_void_p
    buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    source = DataBlob(len(data), buffer)
    result = DataBlob()
    if not crypt(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        free(result.data)


def profile_file():
    base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    return base / "PhonePad" / "public-profile.dat"


def default_origin():
    app = Path(sys.executable if getattr(sys, "frozen", False) else __file__).parent
    try:
        return https_origin((app / "public-server.txt").read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise ValueError("请在程序旁的 public-server.txt 中填写自己的 HTTPS 服务器地址。")
    except (OSError, ValueError) as error:
        raise ValueError("请检查安装目录中的 public-server.txt，填写有效的 HTTPS 地址。") from error


@dataclass(frozen=True)
class PublicProfile:
    origin: str
    username: str
    device: str
    key: str
    start_public: bool = True


def load_profile():
    try:
        path = profile_file()
        if path.stat().st_size > 8192:
            return None
        data = dpapi(path.read_bytes(), "CryptUnprotectData")
        profile = PublicProfile(**json.loads(data))
        if not valid_key(profile.key) or not profile.device or https_origin(profile.origin) != profile.origin:
            return None
        return profile
    except (OSError, TypeError, ValueError):
        return None


def save_profile(profile):
    save_protected(profile_file(), json.dumps(asdict(profile)).encode("utf-8"))


def load_lan_code():
    path = profile_file().with_name("lan-code.dat")
    try:
        code = dpapi(path.read_bytes(), "CryptUnprotectData")
    except FileNotFoundError:
        return None
    if len(code) != 6 or not code.isdigit():
        raise OSError("内网配对码文件损坏")
    return code.decode("ascii")


def save_lan_code(code):
    save_protected(profile_file().with_name("lan-code.dat"), code.encode("ascii"))


def save_protected(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = dpapi(raw, "CryptProtectData")
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        staged = Path(stream.name)
        stream.write(data)
    try:
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)


async def bind_computer(origin, username, password, name, previous=None):
    endpoint = origin + PUBLIC_PATH + "agent/bind"
    payload = {"username": username, "password": password, "name": name}
    if previous and previous.origin == origin and previous.username == username:
        payload["device"] = previous.device
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
            async with session.post(endpoint, json=payload, allow_redirects=False) as response:
                status, data = response.status, json_object(await response.read())
            if status == 404 and "device" in payload:
                del payload["device"]
                async with session.post(endpoint, json=payload, allow_redirects=False) as response:
                    status, data = response.status, json_object(await response.read())
    except aiohttp.ClientConnectorCertificateError as failure:
        raise ValueError("服务器 HTTPS 证书校验失败。") from failure
    except (aiohttp.ClientError, OSError, TimeoutError) as failure:
        raise ValueError("暂时无法联系远程服务器。") from failure
    if status != 200:
        raise ValueError(data.get("error") or "服务器未提供多人版绑定服务。")
    device, key = data.get("device"), data.get("key")
    if (not isinstance(device, str) or len(device) != 16 or not device.isascii()
            or not all(char.isalnum() or char in "_-" for char in device) or not valid_key(key)):
        raise ValueError("服务器返回的设备绑定信息无效。")
    return PublicProfile(origin, username, device, key)
