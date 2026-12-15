# 从零部署指跃屏

## 1. 准备服务器

建议选择预装 Docker 的 Linux 云镜像。没有 Docker 时请先按 [Docker 安装指南](https://docs.docker.com/engine/install/) 安装引擎和 Compose 插件。

1. 在域名控制台添加 A 记录。主机记录填 pad，记录值填服务器公网 IPv4。假设域名是 example.com，得到 pad.example.com。
2. 在云安全组和系统防火墙允许 TCP 80、443，无需公开 8080。
3. 登录服务器终端，运行 `git --version`、`curl --version`、`docker info` 和 `docker compose version`。提示找不到命令时先安装对应工具。
4. 已有宝塔或 Nginx 占用端口时请使用独立服务器或下方反向代理方案，不要停止原网站。

## 2. 复制整行到服务器终端

```bash
git clone --depth 1 https://gitee.com/wzm601713/wireless-keyboard-and-mouse.git zhiyueping && cd zhiyueping && bash deploy.sh
```

输入实际域名，不带 https:// 或斜线。创建管理员账号，输入两次密码，输入时不会显示字符。首次启动需要下载镜像和约 31 MB 的客户端。Caddy 自动申请证书。脚本不会更改防火墙或 DNS。

## 3. 让第一台电脑上线

1. 打开 `https://你的域名/public/` 注册普通账号。后台账号与普通账号独立。
2. 在被控电脑上从这个页面下载 ZIP，点「全部解压」。保持 public-server.txt 和 指跃屏.exe 在同一目录。首次绑定前确认二维码下方是自己的域名。
3. 若显示旧地址，先从托盘退出，在资源管理器打开 `%LOCALAPPDATA%\PhonePad`，备份并重命名 public-profile.dat 后重新启动。切换前可在原站解绑。
4. 客户端登录普通账号。手机关闭 Wi-Fi，用流量打开同一网址，选择在线电脑，确认能看到桌面并移动鼠标。
5. 管理后台为 `https://你的域名/public/admin/`。默认允许注册，私人使用时建好账号后可暂停注册。

## 维护与故障处理

在原来的 zhiyueping 目录操作。

| 情况 | 处理 |
| --- | --- |
| 部署中断 | 修正 .env 中的域名后运行 `bash deploy.sh`，已有管理员不会重置 |
| 网页打不开 | 查看 `docker compose ps` 和 `docker compose logs --tail=60`，检查域名解析、端口及证书 |
| 忘记管理密码 | `docker compose exec relay python relay_accounts.py` 重新设置后执行 `docker compose restart relay` |
| 更新 | 先备份，再运行 `git pull --ff-only && bash deploy.sh` |
| 暂停与恢复 | `docker compose stop` 和 `docker compose start` |

账号和设备保存在 relay-data 卷。请勿删除数据卷。以下备份包含敏感数据，请妥善保管。

```bash
docker compose exec -T relay python -c "import sqlite3; s=sqlite3.connect('/data/phonepad.sqlite3'); d=sqlite3.connect('/tmp/backup.db'); s.backup(d); d.close()"
docker compose cp relay:/tmp/backup.db ./backup-$(date +%Y%m%d-%H%M%S).db
```

## 下载来源与隐私

脚本从项目发布站获取固定版本的程序，校验 SHA-256 后打包。已缓存的相同版本可以复用。客户端检查更新仍访问项目发布站。账号和远程流量经所选中继传输，中继能接触转发内容，请使用可信服务器。内网模式仅限可信网络。

### 复用已有反向代理

用 Python 3.12 安装 `requirements-relay.txt`，设置 `PHONEPAD_ORIGIN=https://你的服务器` 和 `PHONEPAD_DB=/持久化目录/phonepad.sqlite3`，然后运行 `python3 multi_relay.py`。它默认监听 `127.0.0.1:8080`。将 `/public/`（保留前缀）及其 WebSocket 升级转发到该进程，保留原始 `Host`，覆盖 `X-Forwarded-Proto` 为 `https`，并将 `X-Real-IP` 覆盖为客户端 IP。旧版单机中继仍可使用自己的入口及 `relay_server.py` 启动方式。


手动部署时设置 PHONEPAD_BUNDLE 为可写的 ZIP 绝对路径。将 deploy/bootstrap.py 复制到项目根目录，在与服务相同的环境运行 python bootstrap.py，再启动中继。
