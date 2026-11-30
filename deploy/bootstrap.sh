#!/usr/bin/env bash
# CS Legends 服务器初始化（Ubuntu 22.04 / 24.04，root 执行，可重复运行）
#   bash bootstrap.sh
set -euo pipefail

APP_USER=cslegends
ROOT=/srv/cs_legends
MEM_MB=$(awk '/MemTotal/{printf "%d", $2/1024}' /proc/meminfo)
log() { printf '\n==> %s\n' "$*"; }

[ "$EUID" -eq 0 ] || { echo "请用 root 执行：sudo bash $0"; exit 1; }

log "1/7 swap（${MEM_MB}MB 内存）"
if swapon --show | grep -q /swapfile; then
  echo "swap 已存在，跳过"
else
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
  echo 'vm.swappiness=10' > /etc/sysctl.d/99-swappiness.conf && sysctl -q --system
fi

log "2/7 时区与日志上限"
timedatectl set-timezone Asia/Shanghai
mkdir -p /etc/systemd/journald.conf.d
printf '[Journal]\nSystemMaxUse=200M\n' > /etc/systemd/journald.conf.d/00-size.conf
systemctl restart systemd-journald

log "3/7 基础软件包"
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y curl ca-certificates gnupg lsb-release apt-transport-https
# Caddy 官方源文档要求的 keyring（部分镜像没有此包，失败不影响后续）
apt-get install -y debian-keyring debian-archive-keyring || true

log "4/7 MySQL 8（只监听本机）"
apt-get install -y mysql-server
if [ "$MEM_MB" -lt 1500 ]; then POOL=96M; else POOL=256M; fi
cat > /etc/mysql/mysql.conf.d/zz-cslegends.cnf <<EOF
[mysqld]
bind-address = 127.0.0.1
innodb_buffer_pool_size = $POOL
performance_schema = OFF
max_connections = 50
character-set-server = utf8mb4
collation-server = utf8mb4_0900_ai_ci
EOF
systemctl enable --now mysql
systemctl restart mysql
mysql -uroot -e "SELECT VERSION() AS version;" || { echo "MySQL 启动失败，看 journalctl -u mysql"; exit 1; }

log "5/7 uv（独立 Python，不碰系统 Python）"
if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh
fi
uv --version

log "6/7 运行用户与目录"
id -u "$APP_USER" >/dev/null 2>&1 || useradd --system --create-home --shell /bin/bash "$APP_USER"
install -d -o "$APP_USER" -g "$APP_USER" -m 755 "$ROOT"
install -d -o "$APP_USER" -g "$APP_USER" -m 750 "$ROOT"/{releases,incoming,backup,shared}
chown -R "$APP_USER:$APP_USER" "$ROOT"

log "7/7 Caddy（自动 HTTPS，域名解析前不启动）"
if [ ! -f /usr/share/keyrings/caddy-stable-archive-keyring.gpg ]; then
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' \
    | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' \
    > /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -y
fi
apt-get install -y caddy
systemctl disable --now caddy 2>/dev/null || true

cat <<'EOF'

完成。接下来：
  1) 上传发布包：参见 docs/DEPLOY.md 第 3 步
  2) 建库并灌数据：docs/DEPLOY.md 第 2 步
  3) 首次部署：docs/DEPLOY.md 第 4 步

自检：
  free -m            # 看 swap 是否 2048
  mysql -uroot -e 'SELECT @@innodb_buffer_pool_size/1024/1024 AS pool_mb;'
  systemctl status mysql --no-pager | head -3
EOF
