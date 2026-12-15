"""Prepare the Windows download before exposing a self-hosted relay."""
from hashlib import sha256
import os
from pathlib import Path
from subprocess import run
import sys
from urllib.request import urlopen
from zipfile import ZipFile

from relay_accounts import Accounts
from relay_protocol import https_origin


VERSION = 18
DIGEST = "7f5407fd0983fa18c2444884689e0fbf9b7d20c944998514fe2b56e8b84eb199"
URL = f"https://pad.example.com/example-updates/PhonePad-v{VERSION}.exe"


def build_bundle(target, origin):
    origin = https_origin(origin)
    cached = target.with_name(f"client-v{VERSION}.exe")
    if not cached.exists() or sha256(cached.read_bytes()).hexdigest() != DIGEST:
        with urlopen(URL, timeout=90) as response:
            data = response.read(64 * 1024 * 1024)
        if sha256(data).hexdigest() != DIGEST:
            raise RuntimeError("客户端校验失败，已停止发布")
        cached.write_bytes(data)
    stage = target.with_suffix(".tmp")
    with ZipFile(stage, "w") as archive:
        archive.write(cached, "指跃屏.exe")
        archive.writestr("public-server.txt", origin)
    stage.replace(target)


if __name__ == "__main__":
    build_bundle(Path(os.environ["PHONEPAD_BUNDLE"]), os.environ["PHONEPAD_ORIGIN"])
    db = Accounts(os.environ["PHONEPAD_DB"])
    initialized = db.administrator() is not None
    db.close()
    if not initialized:
        print("请设置独立的后台管理员账号和密码。密码输入时不会显示。", flush=True)
        run([sys.executable, "relay_accounts.py"], check=True)
    else:
        print("已保留现有管理员和用户数据。")
