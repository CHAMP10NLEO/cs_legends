"""生成一份可直接上线的生产环境配置。

用法::

    python scripts/gen_prod_env.py --domain example.com

产物（默认在 ``deploy/`` 下，均被 .gitignore 的 ``.env.*`` 规则忽略）：

* ``.env.production``           —— 环境变量，含随机 JWT 密钥与数据库密码
* ``.env.production.mysql.sql`` —— 建库建号授权，用 root 执行一次

脚本只做两件事：生成足够强的随机值、把「生产环境必须遵守的约束」写进注释。
真正的校验在 ``cs_player.config`` 里，启动时会再次检查。
"""

from __future__ import annotations

import argparse
import re
import secrets
import stat
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = PROJECT_ROOT / "deploy" / ".env.production"

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


def render_env(db_url: str, jwt_secret: str, domain: str | None) -> str:
    """渲染生产环境变量文件。"""
    domain_note = f"（站点域名：{domain}）" if domain else ""
    return f"""# CS Legends 生产环境配置{domain_note}
# 由 scripts/gen_prod_env.py 生成，请勿提交到 git。
# 部署位置：/srv/cs_legends/shared/.env
# 权限：chown cslegends:cslegends .env && chmod 600 .env

# ── 运行环境 ─────────────────────────────────────────────
CS_LEGENDS_ENV=prod

# ── 数据源（MySQL 为主）──────────────────────────────────
# 专用账号，仅 DML 权限；建表/迁移用 root 执行 docs/db-schema.sql
CS_LEGENDS_DB_URL={db_url}

# 生产环境不要打开下面这行：打开后不读库，页面会停在 JSON 快照上
# CS_LEGENDS_DATA_SOURCE=json

# ── 认证密钥 ────────────────────────────────────────────
# HS256，≥32 字符。泄露 = 任何人可伪造登录态；更换 = 全体 access token 失效。
CS_LEGENDS_JWT_SECRET={jwt_secret}

# ── Cookie ─────────────────────────────────────────────
CS_LEGENDS_COOKIE_SECURE=true
# 需要跨子域共享登录态时才填，例如 .example.com
# CS_LEGENDS_COOKIE_DOMAIN=

# ── 进程级 ─────────────────────────────────────────────
PYTHONUNBUFFERED=1
PYTHONIOENCODING=utf-8
TZ=Asia/Shanghai

# ── 运维备忘 ────────────────────────────────────────────
# 1. 反代之后必须信任代理头，否则 303 跳转会退化成 http://：
#      uvicorn cs_player.app:app --host 127.0.0.1 --port 8000 \\
#        --proxy-headers --forwarded-allow-ips=127.0.0.1
# 2. 备份用独立的只读账号，写进 /root/.my.cnf，不要复用上面这个密码。
"""


def render_sql(db_name: str, db_user: str, db_host: str, password: str) -> str:
    """渲染建库、建号、授权语句（用 root 执行一次）。"""
    return f"""-- CS Legends 生产库初始化：库 + 应用账号（只做一次，用 root 执行）
-- mysql -uroot -p < .env.production.mysql.sql

CREATE DATABASE IF NOT EXISTS `{db_name}`
  CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE USER IF NOT EXISTS '{db_user}'@'{db_host}' IDENTIFIED BY '{password}';
ALTER USER '{db_user}'@'{db_host}' IDENTIFIED BY '{password}';

-- 应用只需要读写数据，不需要建表/改表（DDL 由运维用 root 执行）
GRANT SELECT, INSERT, UPDATE, DELETE ON `{db_name}`.* TO '{db_user}'@'{db_host}';
FLUSH PRIVILEGES;
"""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    try:  # Windows 上 chmod 只影响只读位，尽力而为
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成生产环境 .env 与 MySQL 初始化 SQL")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="env 输出路径")
    parser.add_argument("--domain", default="", help="站点域名，仅写入注释")
    parser.add_argument("--db-host", default="127.0.0.1")
    parser.add_argument("--db-port", default="3306")
    parser.add_argument("--db-name", default="cs_legends")
    parser.add_argument("--db-user", default="cs_legends")
    parser.add_argument("--force", action="store_true", help="覆盖已存在的产物")
    args = parser.parse_args(argv)

    for name in (args.db_name, args.db_user):
        if not _IDENTIFIER.match(name):
            parser.error(f"非法标识符：{name}")

    env_path: Path = args.out
    sql_path = env_path.with_name(env_path.name + ".mysql.sql")
    if not args.force:
        existing = [p for p in (env_path, sql_path) if p.exists()]
        if existing:
            parser.error("已存在：" + "、".join(str(p) for p in existing) + "（加 --force 覆盖）")

    password = secrets.token_urlsafe(24)  # 32 字符，URL 安全，可直接进连接串
    jwt_secret = secrets.token_urlsafe(48)  # 64 字符
    db_url = (
        f"mysql+pymysql://{args.db_user}:{password}"
        f"@{args.db_host}:{args.db_port}/{args.db_name}?charset=utf8mb4"
    )

    _write(env_path, render_env(db_url, jwt_secret, args.domain or None))
    _write(sql_path, render_sql(args.db_name, args.db_user, args.db_host, password))

    print(f"[ok] 环境变量 : {env_path}")
    print(f"[ok] 初始化 SQL: {sql_path}")
    print()
    print("下一步：")
    print(f"  1) 用 root 执行：mysql -uroot -p < \"{sql_path}\"")
    print("  2) 建表 + 灌数据（空库上执行，db-schema.sql 开头的 DROP 无副作用）：")
    print("       mysql -uroot -p < docs/db-schema.sql")
    print("       mysql -uroot -p < scripts/seed.sql")
    print("  3) 把 env 内容拷到 /srv/cs_legends/shared/.env，chmod 600、属主 cslegends")
    print("  4) systemctl restart cs-legends，然后 curl /api/health 应返回 source=db")
    print()
    print("注意：两个产物都不进 git；密码只在 .env 与 .mysql.sql 里，别贴到聊天或工单。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
