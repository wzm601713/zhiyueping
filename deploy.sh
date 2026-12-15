#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
trap 'echo "部署未完成。请查看上方错误和 docs/DEPLOY.md。修复后可重复运行。" >&2' ERR
docker compose version
docker info >/dev/null
if [[ ! -e .env ]]; then
    read -rp "请输入已解析的域名（如 pad.example.com，不带 https://）：" domain
    domain=${domain,,}
    if [[ ! "$domain" =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$ ]]; then
        echo "域名格式错误，请检查后重试。"
        exit 1
    fi
    (umask 077; echo "PHONEPAD_DOMAIN=$domain" > .env)
fi
domain=$(sed -n 's/^PHONEPAD_DOMAIN=//p' .env)
export PHONEPAD_DOMAIN="$domain"
docker compose config --quiet
echo "正在构建服务并准备 Windows 下载包…"
docker compose build relay
docker compose run --rm --no-deps relay python bootstrap.py
docker compose up -d
echo "正在等待 HTTPS 证书和中继服务…"
for i in {1..40}; do
    if curl -fsS --max-time 4 "https://$domain/public/registration" 2>/dev/null | grep -q registration &&
       curl -fsSI --max-time 4 "https://$domain/public/download" 2>/dev/null | grep -qi application/zip; then
        echo "用户入口 https://$domain/public/"
        echo "管理后台 https://$domain/public/admin/"
        exit 0
    fi
    sleep 3
done
echo "服务已启动，但公网验证未通过。请检查 DNS、80/443 端口和 docker compose logs --tail=60。"
exit 1
