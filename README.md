# PhonePad 手机触控板

用手机或另一台电脑的浏览器控制 Windows 电脑。两种连接模式均支持触控板、实时键盘、远程桌面和系统声音。

## 连接模式

- **局域网**在同一 Wi-Fi 或有线网络内使用。打开 Windows 端显示的本地地址或二维码即可配对。
- **公网**适合手机流量、异地 Wi-Fi 等场景。一个中继可供多人使用。每个账号只能看到、配对、操作自己绑定的电脑。

## 公网直连

1. 打开中继的 `https://你的服务器/public/` 注册账号。Windows PhonePad 选择「公网」，用该账号登录并绑定本机。绑定凭据由 Windows 加密保存在当前用户配置中。
2. 在手机浏览器登录同一账号，从「我的电脑」选择在线设备并点击「连接电脑」，即可打开远程桌面。手机扫描新版 Windows 端的二维码，也可以直接打开这台电脑。
3. 新版 Windows PhonePad 在公网模式在线时自动共享桌面。切回「局域网」、在系统托盘点击「停止公网访问」或退出程序，会结束公网访问。浏览器可在「我的电脑」解绑不用的电脑。

新版 Windows 电脑短暂断网后会尝试重连。恢复公网在线后，再从网页选择电脑即可重新进入远程桌面。PhonePad 每次启动默认进入局域网，切到公网可重用本机上次绑定。尚未升级的多人版电脑仍使用配对码连接。公网通过 HTTPS/WSS 转发，桌面画面和声音占用服务器带宽。

## 自建公网中继

以下步骤适用于装有 Docker Compose 的服务器。已有 HTTPS 反向代理也可以直接接入多人版。

1. 将专用域名（例如 `pad.example.com`）指向服务器，开放 TCP 80、443。Windows 电脑只需能够出站访问 HTTPS。
2. 在服务器上获取本仓库代码。将 `.env.example` 复制为 `.env`，填入域名，不带 `https://`。

   ```sh
   cp .env.example .env
   ```

3. 在仓库根目录启动中继。Caddy 负责申请 HTTPS 证书，打开域名后进入 `/public/`。为用户分发 Windows 包时，可在 `PhonePad.exe` 旁放置 `public-server.txt`，内容为一行服务器 HTTPS 地址，以便首次绑定时自动填好。

   ```sh
   docker compose up -d --build
   docker compose logs -f caddy relay
   ```

账号和设备信息保存在 `relay-data` 卷内的 SQLite 数据库中。升级时保留该卷，并按服务的备份策略备份数据库。

### 复用已有反向代理

用 Python 3.12 安装 `requirements-relay.txt`，设置 `PHONEPAD_ORIGIN=https://你的服务器` 和 `PHONEPAD_DB=/持久化目录/phonepad.sqlite3`，然后运行 `python3 multi_relay.py`。它默认监听 `127.0.0.1:8080`。将 `/public/`（保留前缀）及其 WebSocket 升级转发到该进程，保留原始 `Host`，覆盖 `X-Forwarded-Proto` 为 `https`，并将 `X-Real-IP` 覆盖为客户端 IP。旧版单机中继仍可使用自己的入口及 `relay_server.py` 启动方式。

## 远程桌面

1. 公网模式在电脑在线时自动共享主屏幕。局域网模式在被控电脑上点「开启屏幕共享」，这一步会生成新的配对码。
2. 公网网页登录后选择电脑即可进入远程桌面。局域网页面打开电脑显示的完整链接后点「配对并连接」，也可手动点「远程桌面」。
3. 在画面内移动、点击、拖拽或滚动即操作被控电脑。点画面或「键盘」后可打字和使用常见快捷键。按 Shift + Esc 可释放键盘焦点。
4. 在被控电脑窗口或系统托盘的右键菜单选择「停止屏幕共享」，立即撤销当前设备的画面和控制权限。

在远程浏览器点「播放声音」即可听到被控电脑默认播放设备的输出。手机全屏时请点侧边栏的「声音」。点「静音」可关闭远程声音，停止共享也会同时结束声音。更换 Windows 默认播放设备后，重新打开远程声音即可。

手机可以点「远程桌面」后再点「全屏」。PhonePad 会请求系统横屏。浏览器限制旋转时，网页会自动把桌面和工具栏横向显示。

- 双指捏合或张开可缩放，两指一起移动可平移放大后的画面。点「适屏」可还原。
- 单指轻点是鼠标左键。用一根手指滑动可拖拽，放大和平移后也能按当前画面定位。
- 手机全屏时，「声音」「键盘」和「退出」位于桌面画面右侧的独立工具栏。浏览器支持原生全屏时可以隐藏地址栏，其余情况会使用网页的可用区域。

局域网模式使用同一网络内的 WebSocket，公网模式使用 WSS 中继。Windows 锁屏和安全桌面会限制画面采集与输入。

## 连接手机

1. 在 Windows 10 或 Windows 11（x64）上运行 PhonePad。升级时，先从系统托盘退出旧版。
2. 让手机和电脑接入同一个可信局域网。电脑接网线也可以。
3. 用手机相机扫电脑端二维码，或在手机浏览器打开电脑端显示的完整链接，保留末尾的 `#` 和 6 位数字。
4. 手机页面会填好配对码，点「配对并连接」。也可以手动输入电脑显示的 6 位配对码。

## 操作

- 单指滑动移动光标，轻点作左键，连续轻点两次作双击。双指轻点作右键，双指滑动可上下或左右滚动。
- 切换「滚动」后，也能用单指滑动滚动。点「拖拽」后用触控区移动，再点一次松开。
- 解锁手机的屏幕旋转，然后横过手机即可切换横屏。
- 用手机触控板点电脑输入框，识别到输入框时，页面会尝试唤起手机键盘。用电脑鼠标点输入框时，手机会展开实时输入区，点一下输入区即可唤起键盘。也可以手动点「键盘」。
- 打字、退格和回车会实时作用到电脑的输入位置，中文在手机上选词确认后上屏。点手机输入法上的麦克风可听写。
- 勾选「登录 Windows 时自动启动」可在下次登录时从托盘启动。点窗口的 × 会收进系统托盘。要断开手机并停止服务，选「退出程序」。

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
py -3.12 -m PyInstaller --onedir --windowed --exclude-module numpy --hidden-import comtypes.gen.UIAutomationClient --hidden-import PIL.JpegImagePlugin --hidden-import _portaudiowpatch --name PhonePad --icon phonepad.ico --add-data 'web;web' --add-data 'phonepad.ico;.' main.py
```

打包后，运行 `dist\PhonePad\PhonePad.exe`。请把相邻的 `_internal` 文件夹和程序放在一起。

## 连接问题

- Windows 若弹出防火墙提示，只在可信的专用网络上允许访问。出现连接超时时，检查设备是否在同一局域网，以及路由器是否开启了访客网络或设备隔离。
- 更换网络后，在电脑端点「刷新地址」。配对码每 5 分钟更新，二维码和链接会一起换新。
- 一次只能配对一台设备。要切换控制端，在 Windows 端点「断开设备」后再配对。
- Windows 锁屏、UAC 提示和某些以管理员身份运行的窗口会限制模拟输入。
