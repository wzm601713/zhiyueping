"""Prepare the Windows download before exposing a self-hosted relay."""
from hashlib import sha256
import os
from pathlib import Path
from subprocess import run
import sys
from shutil import copyfile
from zipfile import ZipFile

from relay_accounts import Accounts
from relay_protocol import https_origin


DIGEST = "9c7e5f7937ddc8ee555a33ab22344d37a0de79491de6c42af019268ba93051a6"


def build_bundle(target, origin):
    origin = https_origin(origin)
    package = Path(__file__).with_name("client.zip")
    if sha256(package.read_bytes()).hexdigest() != DIGEST:
        raise RuntimeError("开源客户端包校验失败")
    stage = target.with_suffix(".tmp")
    copyfile(package, stage)
    with ZipFile(stage, "a") as archive:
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
