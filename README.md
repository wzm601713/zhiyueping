# 指跃屏 · Zhiyueping

用手机或电脑浏览器控制 Windows。手机能当触控板和键盘，电脑浏览器直接显示远程桌面。支持系统声音、多设备管理和 4K 静止画面无损细化。

[使用手册](docs/USAGE.md) · [自建指南](docs/DEPLOY.md) · [开发指南](docs/DEVELOPMENT.md)

## 电脑浏览器直接显示远程桌面

选择在线电脑后，点击画面即可用鼠标和实体键盘操作。顶部可切换声音、全屏和主题。下图通过实际浏览器控制页展示模拟的 Windows 桌面。

![电脑浏览器连接书房电脑后的远程桌面](docs/images/desktop-demo.png)

## 手机变成触控板

单指滑动移动光标，轻点是左键，双指轻点是右键，双指滑动滚动页面。点底部的「键盘」可使用手机输入法。

| 触控板 | 手机登录 | 电脑列表 |
| :---: | :---: | :---: |
| ![手机触控板和键盘入口](docs/images/pad-demo.png) | ![登录](docs/images/login.png) | ![设备](docs/images/devices.png) |

## Windows 客户端与管理后台

![Windows 主窗口，使用示例域名](docs/images/windows.png)

![管理后台](docs/images/admin.png)

截图仅使用示例域名和测试数据。请使用自己部署的站点。

## 第一次连接

| 场景 | 被控电脑 | 手机或另一台电脑 |
| --- | --- | --- |
| 同一 Wi-Fi | 打开指跃屏，选「内网」，需要桌面时开启屏幕共享 | 扫码或打开完整链接，点「配对并连接」 |
| 不同网络 | 先在自建网页注册，再在软件登录同一账号 | 登录网页，选择在线设备 |
| 自建服务器 | 从自己的网站下载 ZIP，全部解压后运行 | 在自己的网站注册并登录 |

远程模式在线后自动共享主屏幕。关闭窗口只会最小化。要结束访问，请右键托盘图标选择「停止远程访问」或「退出程序」。仅连接你有权操作的设备。

## 一键部署

准备装有 Git、curl、Docker 和 Docker Compose 的 Linux 服务器。将域名指向服务器，确保 TCP 80 和 443 可用。在服务器终端粘贴整行。

```bash
git clone --depth 1 https://github.com/wzm601713/zhiyueping.git zhiyueping && cd zhiyueping && bash deploy.sh
```

按提示输入域名和管理员账号密码。脚本准备客户端、启动服务并检查 HTTPS。完成后打开输出的用户入口即可下载带域名配置的 Windows 包。已有网站或使用宝塔时先看[自建指南](docs/DEPLOY.md)。

## 许可

本项目采用 [MIT 许可证](LICENSE)。第三方组件保留各自的许可。
