#!/usr/bin/env python3
"""Entrypoint to run the To-Do List web server (CLI and WSGI)."""

from __future__ import annotations

import argparse
import threading
import webbrowser
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer

from todo_app.app import TodoApplication
from todo_app.config import load_settings


class ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True
    allow_reuse_address = True


class QuietWSGIHandler(WSGIRequestHandler):
    server_version = "TodoServer/1.0"
    sys_version = ""

    def log_message(self, format: str, *args: object) -> None:
        super().log_message(format, *args)


def create_application(
    *,
    host: str | None = None,
    port: int | None = None,
    db_path: str | None = None,
    env_file: str | None = None,
) -> tuple[TodoApplication, object]:
    from pathlib import Path

    settings = load_settings(
        env_file=Path(env_file) if env_file else None,
        host=host,
        port=port,
        db_path=db_path,
    )
    return TodoApplication(settings), settings


# Expose standard WSGI callable for Gunicorn / Waitress / uWSGI:
#   gunicorn --workers 2 --bind 127.0.0.1:8000 server:application
application, _default_settings = create_application()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Запуск веб-сервера «Список задач» с JWT-авторизацией.")
    parser.add_argument("--host", default=None, help="Адрес привязки (по умолчанию из .env или 127.0.0.1)")
    parser.add_argument("--port", type=int, default=None, help="Порт сервера (по умолчанию из .env или 8000)")
    parser.add_argument("--db", default=None, help="Путь к файлу SQLite (по умолчанию data/todo.db)")
    parser.add_argument("--env-file", default=None, help="Путь к файлу конфигурации .env")
    parser.add_argument("--open", action="store_true", help="Автоматически открыть главную страницу в браузере")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    app, settings = create_application(
        host=args.host,
        port=args.port,
        db_path=args.db,
        env_file=args.env_file,
    )

    with ThreadingWSGIServer((settings.host, settings.port), QuietWSGIHandler) as httpd:
        httpd.set_app(app)
        url = f"http://{settings.host}:{settings.port}/"
        print(f"Сервер «Список задач» запущен: {url}")
        print(f"База данных SQLite: {settings.db_path}")
        if args.open:
            threading.Timer(0.3, lambda: webbrowser.open(url)).start()
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nОстановка сервера...")


if __name__ == "__main__":
    main()
