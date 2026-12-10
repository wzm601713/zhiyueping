# PhonePad 手机触控板

用手机或另一台电脑的浏览器，在同一局域网内控制 Windows 电脑。手机可以当触控板和键盘，另一台电脑可以查看并操作共享的 Windows 桌面。

## 远程桌面

1. 在被控电脑上运行 PhonePad，点「开启屏幕共享」。共享的是 Windows 主屏幕，这一步会为远程设备生成新的配对码。
2. 在同一局域网的另一台电脑上打开完整链接，点「配对并连接」。浏览器会打开远程桌面，也可以手动点「远程桌面」。
3. 在画面内移动、点击、拖拽或滚动即操作被控电脑。点画面或「键盘」后可打字和使用常见快捷键。按 Shift + Esc 可释放键盘焦点。
4. 在被控电脑窗口或系统托盘的右键菜单选择「停止屏幕共享」，立即撤销当前设备的画面和控制权限。

手机可以点「远程桌面」后再点「全屏」，竖屏和横屏都可使用。全屏时，轻触画面可操作鼠标，使用浮动的「键盘」按钮打开或收起输入法，点「退出」回到普通视图。支持原生全屏的浏览器会隐藏浏览器界面，其余浏览器会将画面铺满当前网页区域。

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
py -3.12 -m PyInstaller --onedir --windowed --exclude-module numpy --hidden-import comtypes.gen.UIAutomationClient --hidden-import PIL.JpegImagePlugin --name PhonePad --icon phonepad.ico --add-data 'web;web' --add-data 'phonepad.ico;.' main.py
```

打包后，运行 `dist\PhonePad\PhonePad.exe`。请把相邻的 `_internal` 文件夹和程序放在一起。

## 连接问题

- Windows 若弹出防火墙提示，只在可信的专用网络上允许访问。出现连接超时时，检查设备是否在同一局域网，以及路由器是否开启了访客网络或设备隔离。
- 更换网络后，在电脑端点「刷新地址」。配对码每 5 分钟更新，二维码和链接会一起换新。
- 一次只能配对一部手机。要换手机，从电脑端点「断开手机」后再配对。
- Windows 锁屏、UAC 提示和某些以管理员身份运行的窗口会限制模拟输入。
