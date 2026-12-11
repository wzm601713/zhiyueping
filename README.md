# PhonePad 手机触控板

用手机或另一台电脑的浏览器控制 Windows 电脑。两种连接模式均支持触控板、实时键盘、远程桌面和系统声音。

## 连接模式

- **局域网**在同一 Wi-Fi 或有线网络内使用。打开 Windows 端显示的本地地址或二维码即可配对。
- **公网**适合手机流量、异地 Wi-Fi 等场景。部署自己的中继后，Windows 端主动连接中继，手机或电脑只需打开 HTTPS 链接。

## 自建公网中继

以下步骤适用于一台装有 Docker Compose 的服务器，每套中继连接一台 Windows 主机。如果服务器已有 HTTPS 反向代理，可按下方说明复用。

1. 将专用域名（例如 `pad.example.com`）指向服务器，开放 TCP 80、443。Windows 电脑只需能够出站访问 HTTPS。
2. 在服务器上获取本仓库代码。将 `.env.example` 复制为 `.env`，填入域名，不带 `https://`。用下面的命令生成两个不同的密钥，分别填入 `PHONEPAD_HOST_KEY` 和 `PHONEPAD_ACCESS_KEY`。将 `.env` 保存在服务器上，并限制文件的读取权限。

   ```sh
   cp .env.example .env
   chmod 600 .env
   python3 -c 'import secrets; print(secrets.token_urlsafe(32)); print(secrets.token_urlsafe(32))'
   ```

3. 在仓库根目录启动中继。Caddy 负责申请 HTTPS 证书，浏览器访问该域名应看到「公网配对」。

   ```sh
   docker compose up -d --build
   docker compose logs -f caddy relay
   ```

4. Windows PhonePad 选择「公网」，填写 `https://你的域名` 和主机密钥，点击「连接中继」。显示「公网已就绪」后，用控制端浏览器打开二维码或完整链接，输入访问密钥，点击「配对并连接」。链接会自动填好 6 位码。手动打开域名时，可输入电脑显示的 6 位码。
5. 需要画面和声音时，在 Windows 端点「开启屏幕共享」，使用更新后的配对码重新配对。控制端打开「远程桌面」，再点「播放声音」即可听到系统声音。

两种模式互斥。切换模式会结束配对、停止共享并生成新码。公网中继断开后，PhonePad 会尝试重连，重连后须重新配对及开启共享。每次启动 PhonePad 默认进入局域网，公网地址和主机密钥只保留到本次程序退出。

访问密钥和每 5 分钟更新的配对码共同授权浏览器，配对码尝试次数由 Windows 主机限制。主机密钥只填入 Windows 端。传输使用 HTTPS/WSS，TLS 在你自己的反向代理终止，中继可接触经它转发的内容。公网模式的屏幕和声音占用服务器带宽。

### 复用已有反向代理

用 Python 3.12 安装 `requirements-relay.txt`，设置上面的两个密钥和 `PHONEPAD_ORIGIN=https://你的域名`，然后运行 `python3 relay_server.py`。它默认监听 `127.0.0.1:8080`。让反向代理将专用域名的 HTTPS 请求和 WebSocket 升级转发到该进程，保留原始 `Host`，并覆盖 `X-Forwarded-Proto` 为 `https`。保持后端端口只供反向代理使用。

## 远程桌面

1. 在被控电脑上运行 PhonePad，点「开启屏幕共享」。共享的是 Windows 主屏幕，这一步会为远程设备生成新的配对码。
2. 在另一台电脑上打开当前模式的完整链接，点「配对并连接」。浏览器会打开远程桌面，也可以手动点「远程桌面」。
3. 在画面内移动、点击、拖拽或滚动即操作被控电脑。点画面或「键盘」后可打字和使用常见快捷键。按 Shift + Esc 可释放键盘焦点。
4. 在被控电脑窗口或系统托盘的右键菜单选择「停止屏幕共享」，立即撤销当前设备的画面和控制权限。

在远程浏览器点「播放声音」即可听到被控电脑默认播放设备的输出。手机全屏时请点侧边栏的「声音」。点「静音」可关闭远程声音，停止共享也会同时结束声音。更换 Windows 默认播放设备后，重新打开远程声音即可。

手机可以点「远程桌面」后再点「全屏」。PhonePad 会请求系统横屏。浏览器限制旋转时，网页会自动把桌面和工具栏横向显示。

- 双指捏合或张开可缩放，两指一起移动可平移放大后的画面。点「适屏」可还原。
- 单指轻点是鼠标左键。用一根手指滑动可拖拽，放大和平移后也能按当前画面定位。
- 手机全屏时，「声音」「键盘」和「退出」位于桌面画面右侧的独立工具栏。浏览器支持原生全屏时可以隐藏地址栏，其余情况会使用网页的可用区域。

共享默认关闭，每次使用时需要在被控端开启。画面通过局域网 WebSocket 传输，请在可信的局域网使用。Windows 锁屏和安全桌面会限制画面采集与输入。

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
