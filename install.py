#!/usr/bin/env python3
"""Server setup and deployment preparation script for the To-Do List app."""

from __future__ import annotations

import argparse
import getpass
import os
import platform
import re
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

from todo_app.config import BASE_DIR
from todo_app.db import Database

DOMAIN_PATTERN = re.compile(r"^[a-zA-Z0-9.-]{1,253}$")
USER_PATTERN = re.compile(r"^[a-zA-Z0-9_.-]{1,64}$")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Установка и настройка сервера «Список задач» (БД, JWT-секрет, systemd и Nginx)."
    )
    parser.add_argument("--host", default="127.0.0.1", help="Адрес привязки сервера (по умолчанию 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Порт сервера (по умолчанию 8000)")
    parser.add_argument("--domain", default="todo.example.com", help="Домен для шаблона Nginx")
    parser.add_argument(
        "--service-user",
        default=os.environ.get("SUDO_USER") or getpass.getuser(),
        help="Пользователь Linux для systemd-сервиса",
    )
    parser.add_argument(
        "--secure-cookies",
        dest="secure_cookies",
        action="store_true",
        default=True,
        help="Включить флаг Secure для JWT-cookie (по умолчанию)",
    )
    parser.add_argument(
        "--insecure-cookies",
        dest="secure_cookies",
        action="store_false",
        help="Отключить Secure для локального HTTP (небезопасно для публикации)",
    )
    parser.add_argument(
        "--https",
        action="store_true",
        help="Сгенерировать HTTPS-конфигурацию Nginx после получения TLS-сертификата",
    )
    parser.add_argument("--force-env", action="store_true", help="Пересоздать .env (включая новый TODO_JWT_SECRET)")
    parser.add_argument(
        "--install-systemd",
        action="store_true",
        help="Установить и запустить systemd-сервис (только Linux, требуются права root/sudo)",
    )
    return parser.parse_args()


def ensure_python_version() -> None:
    if sys.version_info < (3, 10):
        raise SystemExit(
            f"Требуется Python 3.10 или новее (обнаружен {platform.python_version()})."
        )


def write_env_file(
    env_path: Path,
    *,
    host: str,
    port: int,
    secure_cookies: bool,
    force: bool,
) -> bool:
    if env_path.exists() and not force:
        return False

    secret = secrets.token_urlsafe(48)
    content = "\n".join(
        [
            "# Конфигурация сервера «Список задач»",
            f"TODO_HOST={host}",
            f"TODO_PORT={port}",
            "TODO_DB_PATH=data/todo.db",
            f"TODO_JWT_SECRET={secret}",
            "TODO_JWT_TTL=604800",
            f"TODO_COOKIE_SECURE={'true' if secure_cookies else 'false'}",
            "",
        ]
    )
    env_path.write_text(content, encoding="utf-8")
    try:
        os.chmod(env_path, 0o600)
    except OSError:
        pass
    return True


def generate_deploy_configs(
    deploy_dir: Path,
    *,
    port: int,
    domain: str,
    service_user: str,
    https: bool = False,
) -> tuple[Path, Path]:
    deploy_dir.mkdir(parents=True, exist_ok=True)
    python_exec = Path(sys.executable).resolve()
    app_dir = BASE_DIR.resolve()

    systemd_path = deploy_dir / "todo-list.service"
    systemd_unit = "\n".join(
        [
            "[Unit]",
            "Description=To-Do List Web Server (JWT + SQLite)",
            "After=network.target",
            "",
            "[Service]",
            "Type=simple",
            f"User={service_user}",
            f"WorkingDirectory={app_dir}",
            f"EnvironmentFile={app_dir / '.env'}",
            f"ExecStart={python_exec} {app_dir / 'server.py'}",
            "Restart=on-failure",
            "RestartSec=3",
            "NoNewPrivileges=true",
            "",
            "[Install]",
            "WantedBy=multi-user.target",
            "",
        ]
    )
    systemd_path.write_text(systemd_unit, encoding="utf-8")

    nginx_path = deploy_dir / "nginx.conf"
    if https:
        nginx_servers = [
            "server {",
            "    listen 80;",
            f"    server_name {domain};",
            "",
            "    location ^~ /.well-known/acme-challenge/ {",
            "        root /var/www/certbot;",
            "    }",
            "",
            f"    location / {{ return 301 https://{domain}$request_uri; }}",
            "}",
            "",
            "server {",
            "    listen 443 ssl;",
            f"    server_name {domain};",
            f"    ssl_certificate /etc/letsencrypt/live/{domain}/fullchain.pem;",
            f"    ssl_certificate_key /etc/letsencrypt/live/{domain}/privkey.pem;",
            "    ssl_protocols TLSv1.2 TLSv1.3;",
            "    add_header Strict-Transport-Security \"max-age=31536000\" always;",
            "",
            "    client_max_body_size 1m;",
            "",
            "    location / {",
            f"        proxy_pass http://127.0.0.1:{port};",
            "        proxy_http_version 1.1;",
            "        proxy_set_header Host $host;",
            "        proxy_set_header X-Real-IP $remote_addr;",
            "        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;",
            "        proxy_set_header X-Forwarded-Proto $scheme;",
            "    }",
            "}",
            "",
        ]
    else:
        nginx_servers = [
            "server {",
            "    listen 80;",
            f"    server_name {domain};",
            "",
            "    location ^~ /.well-known/acme-challenge/ {",
            "        root /var/www/certbot;",
            "    }",
            "",
            "    location / { return 404; }",
            "}",
            "",
        ]
    nginx_conf = "\n".join(nginx_servers)
    nginx_path.write_text(nginx_conf, encoding="utf-8")
    return systemd_path, nginx_path


def install_systemd_unit(systemd_path: Path) -> None:
    if os.name != "posix":
        raise SystemExit("Установка systemd-сервиса поддерживается только на Linux.")

    target = Path("/etc/systemd/system/todo-list.service")
    try:
        shutil.copyfile(systemd_path, target)
        subprocess.run(["systemctl", "daemon-reload"], check=True)
        subprocess.run(["systemctl", "enable", "--now", "todo-list.service"], check=True)
    except PermissionError as exc:
        raise SystemExit(
            "Недостаточно прав для записи в /etc/systemd/system. Запустите с sudo."
        ) from exc


def main() -> None:
    ensure_python_version()
    args = parse_args()

    if not (1 <= args.port <= 65535):
        raise SystemExit("Порт должен быть в диапазоне 1..65535.")
    if not DOMAIN_PATTERN.match(args.domain):
        raise SystemExit("Некорректное имя домена для Nginx.")
    if not USER_PATTERN.match(args.service_user):
        raise SystemExit("Некорректное имя пользователя для systemd.")
    if args.https:
        cert_dir = Path("/etc/letsencrypt/live") / args.domain
        if not (cert_dir / "fullchain.pem").is_file() or not (cert_dir / "privkey.pem").is_file():
            raise SystemExit(
                f"TLS-сертификат не найден в {cert_dir}. Сначала получите сертификат Certbot, "
                "затем запустите установщик с --https."
            )

    data_dir = BASE_DIR / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "todo.db"
    Database(db_path)

    env_path = BASE_DIR / ".env"
    created_env = write_env_file(
        env_path,
        host=args.host,
        port=args.port,
        secure_cookies=args.secure_cookies,
        force=args.force_env,
    )

    systemd_path, nginx_path = generate_deploy_configs(
        BASE_DIR / "deploy",
        port=args.port,
        domain=args.domain,
        service_user=args.service_user,
        https=args.https,
    )

    print("Установка завершена:")
    print(f"  - База данных SQLite готова: {db_path}")
    if created_env:
        print(f"  - Создан файл конфигурации и JWT-секрет: {env_path}")
    else:
        print(f"  - Существующий .env сохранён без изменений: {env_path}")
    print(f"  - Шаблон systemd: {systemd_path}")
    print(f"  - Шаблон Nginx:   {nginx_path}")

    if args.install_systemd:
        install_systemd_unit(systemd_path)
        print("  - Сервис todo-list.service установлен и запущен через systemd.")
    else:
        print("\nЗапуск сервера вручную:")
        print(f"  {Path(sys.executable).name} server.py")
        print("\nДля автозапуска на Linux-сервере:")
        print(f"  sudo {Path(sys.executable).name} install.py --install-systemd")


if __name__ == "__main__":
    main()
