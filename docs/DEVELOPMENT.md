# 开发指南

| 目录或文件 | 职责 |
| --- | --- |
| main.py、windows_desktop.py | Windows 窗口与托盘 |
| host.py、mouse_input.py、text_focus.py | 本机服务、鼠标和键盘 |
| screen_capture.py、system_audio.py | 画面及声音 |
| relay_agent.py、public_profile.py | 设备绑定和中继连接 |
| multi_relay.py、relay_accounts.py | 多人中继、账号和管理接口 |
| web/、admin/ | 用户网页与后台 |
| deploy/、compose.yaml | 自建服务与预配置客户端 |
| tests/ | 画质和多账号隔离测试 |

保留 PhonePad 协议名、配置目录和签名格式以兼容旧设备。

## 从源码运行

需要 Windows x64 和带 Tkinter 的 Python 3.12。在仓库根目录打开 PowerShell。

```powershell
py -3.12 -m pip install -r requirements.txt
py -3.12 main.py
```

## 打包

```powershell
py -3.12 -m pip install pyinstaller==6.11.1
py -3.12 -c "import os; from pathlib import Path; from comtypes.client import GetModule; GetModule(str(Path(os.environ['SystemRoot']) / 'System32' / 'UIAutomationCore.dll'))"
py -3.12 -m PyInstaller --onefile --windowed --exclude-module numpy --hidden-import comtypes.gen.UIAutomationClient --hidden-import PIL.JpegImagePlugin --hidden-import PIL.PngImagePlugin --hidden-import _portaudiowpatch --name 指跃屏 --icon phonepad.ico --add-data 'web;web' --add-data 'phonepad.ico;.' main.py
```

运行 dist 中的单文件程序。

## 测试

在项目根目录运行 `py -3.12 -m unittest discover -s tests`。为 127.0.0.1 准备本地测试证书后运行 `py -3.12 tests/multi_relay_smoke.py --cert cert.pem --key key.pem --account-connect --admin`。使用临时数据库，勿提交证书私钥。

自行发布时同步维护 updater.py 的签名公钥、更新地址及 deploy/bootstrap.py 的摘要。用打包后的指跃屏.exe 和依赖许可文件生成 deploy/client.zip，不能包含 public-server.txt 或个人配置。不要提交签名私钥。
