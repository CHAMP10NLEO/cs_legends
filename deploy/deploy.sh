#!/usr/bin/env bash
# 服务器端发布：解包 → 装依赖 → 切 current → 重启（root 执行）
#   sudo bash deploy.sh /srv/cs_legends/incoming/cs-legends.tar.gz
set -euo pipefail

ROOT=/srv/cs_legends
APP_USER=cslegends
TARBALL=${1:?用法: sudo bash deploy.sh <发布包.tar.gz>}

[ -f "$TARBALL" ] || { echo "找不到发布包：$TARBALL"; exit 1; }

TS=$(date +%Y%m%d-%H%M%S)
REL="$ROOT/releases/$TS"
echo "==> 解包到 $REL"
install -d -o "$APP_USER" -g "$APP_USER" "$REL"
sudo -u "$APP_USER" tar -xzf "$TARBALL" -C "$REL" --strip-components=1

echo "==> 同步依赖（共享 venv：$ROOT/venv）"
cd "$REL"
export UV_PROJECT_ENVIRONMENT="$ROOT/venv"
export UV_DEFAULT_INDEX="${UV_DEFAULT_INDEX:-https://pypi.tuna.tsinghua.edu.cn/simple}"
sudo -u "$APP_USER" --preserve-env=UV_PROJECT_ENVIRONMENT,UV_DEFAULT_INDEX \
  uv sync --frozen --no-dev

echo "==> 切换 current 软链接"
ln -sfn "$REL" "$ROOT/current"
chown -h "$APP_USER:$APP_USER" "$ROOT/current"

echo "==> 重启服务"
systemctl restart cs-legends
sleep 2
systemctl is-active --quiet cs-legends || {
  echo "启动失败，看日志：journalctl -u cs-legends -n 50 --no-pager"
  exit 1
}
echo -n "health: "
curl -fsS http://127.0.0.1:8000/api/health
echo
echo "上线完成：$TS（保留最近 5 个版本）"
cd "$ROOT/releases" && ls -1dt */ | tail -n +6 | xargs -r rm -rf
