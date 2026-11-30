# CS Legends —— 部署到云服务器（Ubuntu 22.04 / 24.04）

目标形态：uv（自带 Python）+ MySQL 8（仅本机）+ systemd + Caddy（自动 HTTPS）。
不用 Docker；1C1G 也能跑（需 swap + 调小 MySQL），2C2G 更从容。

---

## 0. 上手前确认

| 事项 | 怎么确认 |
| --- | --- |
| 域名实名认证已通过 | 域名控制台 → 实名认证状态 = 已实名（未通过则无法备案） |
| 服务器是**包年包月**且剩余 ≥3 个月 | 备案硬要求 |
| 已申请**备案服务号**并提交备案 | 控制台 → 备案 → 申请服务号 |
| 备案期间域名**不要**解析到大陆 IP | 否则会被拦截/驳回 |

> 备案审核 7–20 个工作日。这段时间服务器可以先用 `http://公网IP:8000` 自测，
> 但记得测完把安全组的 8000 关掉。

---

## 1. 服务器初始化（一次性，约 5 分钟）

在你自己电脑上上传脚本（换成你的公网 IP）：

```bash
scp deploy/bootstrap.sh root@<公网IP>:/root/
```

登录服务器执行：

```bash
ssh root@<公网IP>
bash /root/bootstrap.sh
```

它会做：2G swap → 时区/日志上限 → MySQL 8（`bind-address=127.0.0.1`、
`innodb_buffer_pool_size` 按内存自动取 96M/256M、关 `performance_schema`）→
装 uv → 建 `cslegends` 用户和 `/srv/cs_legends/{releases,incoming,backup,shared}` → 装 Caddy（先不启动）。

脚本可重复执行，已存在的项会跳过。

---

## 2. 建库 + 灌数据（一次性）

先把库和专用账号建好（**不要用 root 当应用账号**）：

```bash
# 本机生成的 SQL（含随机密码），先上传
scp deploy/.env.production.mysql.sql root@<公网IP>:/root/
```

```bash
mysql -uroot < /root/.env.production.mysql.sql
```

再建表并灌数据。建表脚本和种子数据都在发布包里，所以先把包传上去：

```bash
# 本机
git archive --format=tar.gz --prefix=cs-legends/ -o /tmp/cs-legends.tar.gz HEAD
scp /tmp/cs-legends.tar.gz root@<公网IP>:/srv/cs_legends/incoming/
```

```bash
# 服务器
tar -xzf /srv/cs_legends/incoming/cs-legends.tar.gz -C /tmp
mysql -uroot --default-character-set=utf8mb4 cs_legends < /tmp/cs-legends/docs/db-schema.sql
mysql -uroot --default-character-set=utf8mb4 cs_legends < /tmp/cs-legends/scripts/seed.sql
```

> `db-schema.sql` 开头会 `DROP TABLE`，**只能在空库或确认可清空的库上跑**；
> 以后改表结构请写增量脚本，别重跑它。

校验：

```bash
mysql -uroot -N -e "
  SELECT 'tournament', COUNT(*) FROM cs_legends.tournament
  UNION ALL SELECT 'appearance', COUNT(*) FROM cs_legends.appearance
  UNION ALL SELECT 'matches', COUNT(*) FROM cs_legends.appearance_match
  UNION ALL SELECT 'country', COUNT(*) FROM cs_legends.country;"
```

期望：82 / 82 / 398 / 23。

中文没乱码：`mysql -uroot -e "SELECT name_zh FROM cs_legends.country LIMIT 3;"`

---

## 3. 配置环境变量

把 `deploy/.env.production`（本机生成，含随机密码）传到服务器的固定位置：

```bash
scp deploy/.env.production root@<公网IP>:/srv/cs_legends/shared/.env
```

```bash
chown cslegends:cslegends /srv/cs_legends/shared/.env
chmod 600 /srv/cs_legends/shared/.env
```

它应该长这样（7 行，值按你生成的来）：

```dotenv
CS_LEGENDS_ENV=prod
CS_LEGENDS_DB_URL=mysql+pymysql://cs_legends:<随机密码>@127.0.0.1:3306/cs_legends?charset=utf8mb4
CS_LEGENDS_JWT_SECRET=<64 字符>
CS_LEGENDS_COOKIE_SECURE=true
PYTHONUNBUFFERED=1
PYTHONIOENCODING=utf-8
TZ=Asia/Shanghai
```

**注意**：不要加 `CS_LEGENDS_DATA_SOURCE`（加了会强制走 JSON）；
`CS_LEGENDS_ENV=prod` 下 JWT 密钥短于 32 字符或仍是占位值，程序会直接拒绝启动。

---

## 4. 首次部署

发布包在第 2 步已经传好了（`/srv/cs_legends/incoming/cs-legends.tar.gz`）。
现在把服务单元和部署脚本传上去：

```bash
# 本机
scp deploy/cs-legends.service deploy/Caddyfile deploy/deploy.sh root@<公网IP>:/root/
```

```bash
# 服务器
cp /root/cs-legends.service /etc/systemd/system/cs-legends.service
systemctl daemon-reload
systemctl enable cs-legends

install -m 700 /root/deploy.sh /srv/cs_legends/deploy.sh
bash /srv/cs_legends/deploy.sh /srv/cs_legends/incoming/cs-legends.tar.gz
```

首次 `uv sync` 会下载 Python 3.14 + 依赖，1–3 分钟（国内建议走清华源，脚本已默认）。

### 验证（未接域名也能测）

```bash
journalctl -u cs-legends -n 30 --no-pager      # 不应出现 config 相关 WARNING
curl -s http://127.0.0.1:8000/api/health       # {"status":"ok","source":"db"}
curl -s http://127.0.0.1:8000/api/players/zywoo | head -c 120
```

临时对外测试：安全组放行 8000，浏览器打开 `http://<公网IP>:8000`，测完关掉。

---

## 5. 接域名 + HTTPS（备案通过后）

1. DNS 添加 A 记录：`@` 和 `www` → 公网 IP。
2. 改 Caddyfile 里的域名，然后：

```bash
cp /root/Caddyfile /etc/caddy/Caddyfile
sed -i 's/cs\.example\.com/<你的域名>/' /etc/caddy/Caddyfile
systemctl enable --now caddy
journalctl -u caddy -n 30 --no-pager    # 看到 certificate obtained 即成功
```

Caddy 自动申请 Let's Encrypt 证书（80/443 需在安全组放行）。

**必须**保持 `cs-legends.service` 里的 `--proxy-headers`：去掉它，登录后的 303
会跳到 `http://`，浏览器会丢弃 Secure Cookie，表现为“登录成功但仍显示未登录”。

---

## 6. 备份（上线当天就配）

```bash
mkdir -p /srv/cs_legends/backup
cat > /etc/cron.d/cs-legends-backup <<'EOF'
30 3 * * * root mysqldump --single-transaction --default-character-set=utf8mb4 cs_legends | gzip > /srv/cs_legends/backup/cs_legends-$(date +\%F).sql.gz
40 3 * * * root find /srv/cs_legends/backup -name '*.sql.gz' -mtime +7 -delete
EOF
```

恢复演练（必须做一次）：

```bash
gunzip -c /srv/cs_legends/backup/cs_legends-<日期>.sql.gz | mysql -uroot cs_legends_restore
mysql -uroot -N -e "SELECT COUNT(*) FROM cs_legends_restore.appearance;"
```

---

## 7. 日常发布 / 回滚

发布（停机 1–2 秒）：

```bash
# 本机
git tag -a v1.0.1 -m "..." && git push --tags
git archive --format=tar.gz --prefix=cs-legends/ -o /tmp/cs-legends.tar.gz v1.0.1
scp /tmp/cs-legends.tar.gz root@<IP>:/srv/cs_legends/incoming/

# 服务器
bash /srv/cs_legends/deploy.sh /srv/cs_legends/incoming/cs-legends.tar.gz
```

回滚（切回上一个 release）：

```bash
cd /srv/cs_legends
PREV=$(ls -1dt releases/*/ | sed -n 2p)
ln -sfn "$PREV" current && systemctl restart cs-legends
```

只改内容数据（`zywoo.json`）时：重新生成并灌 `seed.sql`，然后 `systemctl restart`
（`lru_cache` 无 TTL，不重启不生效）。账号表不受影响。

---

## 8. 常见故障

| 现象 | 原因 / 处理 |
| --- | --- |
| `RuntimeError: CS_LEGENDS_JWT_SECRET ...` | 密钥缺失/太短/是占位值，运行 `python scripts/gen_prod_env.py --force` 重新生成 |
| `/api/health` 返回 `source: json` | DB 连不上，程序回退到 JSON 兜底；查 `DB_URL` 密码、`mysql -u cs_legends -p` 能否登录 |
| 登录成功但仍显示未登录 | 少了 `--proxy-headers`，或 `COOKIE_SECURE=false` 与 https 不匹配 |
| 首页 500 / 地球没有轮廓 | 发布包缺 `src/cs_player/data/zywoo.json` 或 `static/data/countries.geojson`（用 `git archive` 打包可避免） |
| `uv sync` 被 OOM 杀掉 | 1G 机器常见，确认 swap 已开，重跑即可续传 |
| 中文变问号 | 导入时漏了 `--default-character-set=utf8mb4`，或 SQL 文件被 Windows 管道重编码 |
