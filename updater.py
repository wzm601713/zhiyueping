"""Signed Windows single-file releases, installed beside the running executable."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import sleep
from urllib.request import urlopen

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


VERSION = 18
BASE = ""  # Set only when operating your own signed release channel.
PUBLIC_KEY = bytes.fromhex("a8b4dda2d0bf495c4485cd09fcbbe583436566d6e586f4f507cbf7acdf201fcf")


def check_release():
    if not BASE:
        raise ValueError("开源版未配置更新服务，请从部署站点获取新版。")
    with urlopen(BASE + "latest.json", timeout=12) as response:
        data = json.loads(response.read(4097))
    try:
        version, size, digest = data["version"], data["size"], data["sha256"]
        if type(version) is not int or type(size) is not int or not 0 < size <= 128 * 1024**2:
            raise ValueError("无效的更新信息")
        signed = f"PhonePad-Windows-x64:{version}:{size}:{digest}".encode()
        Ed25519PublicKey.from_public_bytes(PUBLIC_KEY).verify(bytes.fromhex(data["signature"]), signed)
    except (KeyError, TypeError, InvalidSignature, ValueError) as error:
        raise ValueError("更新信息签名验证失败") from error
    return version, size, digest


def download(release, destination, progress):
    version, size, digest = release
    if version <= VERSION:
        raise ValueError("版本已是最新")
    checksum = sha256()
    total = 0
    with urlopen(BASE + f"PhonePad-v{version}.exe", timeout=30) as response, destination.open("xb") as out:
        while chunk := response.read(256 * 1024):
            total += len(chunk)
            if total > size:
                raise ValueError("更新包大小异常")
            checksum.update(chunk)
            out.write(chunk)
            progress(total * 100 // size)
    if total != size or checksum.hexdigest() != digest:
        raise ValueError("下载不完整或校验失败，请重试")


def launch(executable, *args):
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    return subprocess.Popen([str(executable), *args], env=env, cwd=executable.parent)


def prepare(release, progress):
    current = Path(sys.executable)
    if not getattr(sys, "frozen", False) or current.name.lower() not in ("phonepad.exe", "指跃屏.exe"):
        raise ValueError("请使用正式版指跃屏 进行更新")
    with TemporaryDirectory(dir=current.parent, prefix=".phonepad-") as folder:
        candidate = Path(folder) / "PhonePad.exe"
        download(release, candidate, progress)
        # The new executable runs independently of the locked application file.
        helper = current.with_suffix(".update.exe")
        candidate.replace(helper)
    launch(helper, "--apply-update")


def replace_and_restart(helper):
    target = helper.with_name(helper.name.removesuffix(".update.exe") + ".exe")
    if helper.name not in ("PhonePad.update.exe", "指跃屏.update.exe") or not target.is_file():
        raise ValueError("找不到原安装文件")
    with TemporaryDirectory(dir=target.parent, prefix=".phonepad-") as folder:
        backup = Path(folder) / "previous.exe"
        staged = Path(folder) / "new.exe"
        shutil.copyfile(helper, staged)
        shutil.copyfile(target, backup)
        # Windows keeps the old one-file launcher locked until it finishes cleanup.
        for attempt in range(120):
            try:
                staged.replace(target)
                break
            except PermissionError:
                if attempt == 119:
                    raise
                sleep(.25)
        try:
            process = launch(target, "--updated")
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                return
            if process.returncode:
                raise OSError("新版启动失败")
        except OSError:
            backup.replace(target)
            launch(target)
            raise


def clean_helper():
    helper = Path(sys.executable).with_suffix(".update.exe")
    if not helper.is_file() or helper.read_bytes() != Path(sys.executable).read_bytes():
        return
    for _ in range(60):
        try:
            helper.unlink(missing_ok=True)
            return
        except PermissionError:
            sleep(.25)
