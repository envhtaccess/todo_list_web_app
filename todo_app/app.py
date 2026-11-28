from __future__ import annotations

import json
import re
from http import HTTPStatus
from http.cookies import SimpleCookie
from typing import Any, Callable
from urllib.parse import unquote, urlparse

from todo_app.config import Settings
from todo_app.db import Database, DuplicateUsernameError
from todo_app.security import AuthRateLimiter, JWTError, decode_jwt, encode_jwt

SESSION_COOKIE_NAME = "todo_session"
MAX_BODY_BYTES = 16 * 1024
USERNAME_PATTERN = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")

STATIC_MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


class RequestError(Exception):
    def __init__(
        self,
        status: int,
        message: str,
        *,
        extra_headers: list[tuple[str, str]] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.extra_headers = extra_headers or []


class TodoApplication:
    """Framework-free WSGI application serving static assets and JWT-protected To-Do APIs."""

    def __init__(self, settings: Settings, *, rate_limiter: AuthRateLimiter | None = None) -> None:
        self.settings = settings
        self.db = Database(settings.db_path)
        self.rate_limiter = rate_limiter or AuthRateLimiter(max_attempts=20, window_seconds=60)

    def __call__(self, environ: dict[str, Any], start_response: Callable[..., Any]) -> list[bytes]:
        method = environ.get("REQUEST_METHOD", "GET").upper()
        path = environ.get("PATH_INFO", "/") or "/"
        headers = {
            key[5:].replace("_", "-").lower(): value
            for key, value in environ.items()
            if key.startswith("HTTP_")
        }
        if "CONTENT_TYPE" in environ:
            headers["content-type"] = environ["CONTENT_TYPE"]

        try:
            body_bytes = self._read_body(environ)
            status, extra_headers, payload_bytes, content_type = self._dispatch(
                environ, method, path, headers, body_bytes
            )
        except RequestError as exc:
            status = exc.status
            extra_headers = exc.extra_headers
            content_type = "application/json; charset=utf-8"
            payload_bytes = json.dumps({"error": exc.message}, ensure_ascii=False).encode("utf-8")
        except Exception:
            status = HTTPStatus.INTERNAL_SERVER_ERROR
            extra_headers = []
            content_type = "application/json; charset=utf-8"
            payload_bytes = json.dumps({"error": "Внутренняя ошибка сервера"}, ensure_ascii=False).encode("utf-8")

        status_line = f"{int(status)} {HTTPStatus(int(status)).phrase}"
        response_headers = [
            ("Content-Type", content_type),
            ("Content-Length", str(len(payload_bytes))),
            ("X-Content-Type-Options", "nosniff"),
            ("X-Frame-Options", "DENY"),
            ("Referrer-Policy", "strict-origin-when-cross-origin"),
            *extra_headers,
        ]
        if path.startswith("/api/"):
            response_headers.append(("Cache-Control", "no-store"))
        elif int(status) == HTTPStatus.OK:
            response_headers.append(("Cache-Control", "no-cache"))

        start_response(status_line, response_headers)
        if method == "HEAD":
            return [b""]
        return [payload_bytes]

    def _read_body(self, environ: dict[str, Any]) -> bytes:
        raw_len = environ.get("CONTENT_LENGTH") or "0"
        try:
            length = int(raw_len)
        except ValueError as exc:
            raise RequestError(HTTPStatus.BAD_REQUEST, "Некорректный Content-Length") from exc

        if length < 0 or length > MAX_BODY_BYTES:
            raise RequestError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Слишком большой размер запроса")
        if length == 0:
            return b""
        stream = environ.get("wsgi.input")
        if stream is None:
            return b""
        data = stream.read(length)
        if len(data) != length:
            raise RequestError(HTTPStatus.BAD_REQUEST, "Тело запроса передано не полностью")
        return data

    def _parse_json(self, headers: dict[str, str], body_bytes: bytes) -> dict[str, Any]:
        content_type = headers.get("content-type", "").split(";")[0].strip().lower()
        if content_type != "application/json":
            raise RequestError(
                HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                "Ожидался заголовок Content-Type: application/json",
            )
        if not body_bytes:
            return {}
        try:
            parsed = json.loads(body_bytes.decode("utf-8"))
        except Exception as exc:
            raise RequestError(HTTPStatus.BAD_REQUEST, "Некорректный JSON в теле запроса") from exc
        if not isinstance(parsed, dict):
            raise RequestError(HTTPStatus.BAD_REQUEST, "Ожидался JSON-объект")
        return parsed

    def _verify_same_origin(self, headers: dict[str, str]) -> None:
        host = headers.get("host", "").strip().lower()
        origin = headers.get("origin", "").strip()
        if origin:
            parsed = urlparse(origin)
            if not host or parsed.netloc.lower() != host:
                raise RequestError(HTTPStatus.FORBIDDEN, "Запрос с другого источника запрещён")
            return

        referer = headers.get("referer", "").strip()
        if referer and "authorization" not in headers:
            parsed = urlparse(referer)
            if not host or parsed.netloc.lower() != host:
                raise RequestError(HTTPStatus.FORBIDDEN, "Запрос с другого источника запрещён")

    def _client_ip(self, environ: dict[str, Any], headers: dict[str, str]) -> str:
        if self.settings.trust_proxy:
            forwarded = headers.get("x-forwarded-for", "").split(",")[0].strip()
            if forwarded:
                return forwarded
        return str(environ.get("REMOTE_ADDR") or "unknown")

    def _enforce_auth_rate_limit(self, environ: dict[str, Any], headers: dict[str, str]) -> None:
        ip = self._client_ip(environ, headers)
        allowed, retry_after = self.rate_limiter.check(ip)
        if not allowed:
            raise RequestError(
                HTTPStatus.TOO_MANY_REQUESTS,
                "Слишком много попыток. Повторите позже.",
                extra_headers=[("Retry-After", str(retry_after))],
            )

    def _json_response(
        self,
        status: int,
        data: Any,
        *,
        extra_headers: list[tuple[str, str]] | None = None,
    ) -> tuple[int, list[tuple[str, str]], bytes, str]:
        return (
            status,
            extra_headers or [],
            json.dumps(data, ensure_ascii=False).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    def _build_session_cookie(self, token: str, *, max_age: int) -> tuple[str, str]:
        parts = [
            f"{SESSION_COOKIE_NAME}={token}",
            "Path=/",
            f"Max-Age={max_age}",
            "HttpOnly",
            "SameSite=Lax",
        ]
        if self.settings.cookie_secure:
            parts.append("Secure")
        return ("Set-Cookie", "; ".join(parts))

    def _extract_token(self, headers: dict[str, str]) -> str | None:
        auth_header = headers.get("authorization", "")
        if auth_header.lower().startswith("bearer "):
            token = auth_header[7:].strip()
            if token:
                return token

        raw_cookie = headers.get("cookie")
        if raw_cookie:
            cookie = SimpleCookie()
            try:
                cookie.load(raw_cookie)
            except Exception:
                return None
            if SESSION_COOKIE_NAME in cookie:
                return cookie[SESSION_COOKIE_NAME].value
        return None

    def _require_user(self, headers: dict[str, str]) -> dict[str, Any]:
        token = self._extract_token(headers)
        if not token:
            raise RequestError(HTTPStatus.UNAUTHORIZED, "Требуется авторизация")
        try:
            claims = decode_jwt(token, self.settings.jwt_secret)
        except JWTError as exc:
            raise RequestError(HTTPStatus.UNAUTHORIZED, "Сессия недействительна или истекла") from exc

        if self.db.is_token_revoked(claims["jti"]):
            raise RequestError(HTTPStatus.UNAUTHORIZED, "Сессия завершена. Войдите снова")

        user = self.db.get_user_by_id(int(claims["sub"]))
        if user is None:
            raise RequestError(HTTPStatus.UNAUTHORIZED, "Пользователь не найден")
        return user

    def _validate_credentials(self, payload: dict[str, Any], *, is_register: bool) -> tuple[str, str]:
        raw_username = payload.get("username")
        raw_password = payload.get("password")
        username = raw_username.strip() if isinstance(raw_username, str) else ""
        password = raw_password if isinstance(raw_password, str) else ""

        if not USERNAME_PATTERN.match(username):
            raise RequestError(
                HTTPStatus.BAD_REQUEST,
                "Логин должен содержать 3–32 символа (латинские буквы, цифры, _, ., -).",
            )
        if len(password) < 6 or (is_register and len(password) > 128):
            raise RequestError(
                HTTPStatus.BAD_REQUEST,
                "Пароль должен содержать от 6 до 128 символов.",
            )
        return username, password

    def _dispatch(
        self,
        environ: dict[str, Any],
        method: str,
        path: str,
        headers: dict[str, str],
        body_bytes: bytes,
    ) -> tuple[int, list[tuple[str, str]], bytes, str]:
        if path.startswith("/api/") and method in {"POST", "PATCH", "PUT", "DELETE"}:
            self._verify_same_origin(headers)

        if path == "/api/health" and method == "GET":
            return self._json_response(HTTPStatus.OK, {"status": "ok"})

        if path == "/api/auth/register" and method == "POST":
            self._enforce_auth_rate_limit(environ, headers)
            payload = self._parse_json(headers, body_bytes)
            username, password = self._validate_credentials(payload, is_register=True)
            try:
                user = self.db.create_user(username, password)
            except DuplicateUsernameError as exc:
                raise RequestError(HTTPStatus.CONFLICT, "Пользователь с таким логином уже существует.") from exc

            token = encode_jwt(
                user_id=user["id"],
                username=user["username"],
                secret=self.settings.jwt_secret,
                ttl_seconds=self.settings.jwt_ttl_seconds,
            )
            cookie = self._build_session_cookie(token, max_age=self.settings.jwt_ttl_seconds)
            return self._json_response(
                HTTPStatus.CREATED,
                {"user": user, "token": token},
                extra_headers=[cookie],
            )

        if path == "/api/auth/login" and method == "POST":
            self._enforce_auth_rate_limit(environ, headers)
            payload = self._parse_json(headers, body_bytes)
            username, password = self._validate_credentials(payload, is_register=False)
            user = self.db.authenticate_user(username, password)
            if user is None:
                raise RequestError(HTTPStatus.UNAUTHORIZED, "Неверный логин или пароль.")

            token = encode_jwt(
                user_id=user["id"],
                username=user["username"],
                secret=self.settings.jwt_secret,
                ttl_seconds=self.settings.jwt_ttl_seconds,
            )
            cookie = self._build_session_cookie(token, max_age=self.settings.jwt_ttl_seconds)
            return self._json_response(
                HTTPStatus.OK,
                {"user": user, "token": token},
                extra_headers=[cookie],
            )

        if path == "/api/auth/logout" and method == "POST":
            token = self._extract_token(headers)
            if token:
                try:
                    claims = decode_jwt(token, self.settings.jwt_secret)
                    self.db.revoke_token(claims["jti"], int(claims["exp"]))
                except JWTError:
                    pass
            cookie = self._build_session_cookie("", max_age=0)
            return self._json_response(HTTPStatus.OK, {"ok": True}, extra_headers=[cookie])

        if path == "/api/auth/me" and method == "GET":
            user = self._require_user(headers)
            return self._json_response(HTTPStatus.OK, {"user": user})

        if path == "/api/tasks" and method == "GET":
            user = self._require_user(headers)
            return self._json_response(HTTPStatus.OK, {"tasks": self.db.list_tasks(user["id"])})

        if path == "/api/tasks" and method == "POST":
            user = self._require_user(headers)
            payload = self._parse_json(headers, body_bytes)
            raw_title = payload.get("title")
            title = raw_title.strip() if isinstance(raw_title, str) else ""
            if not title or len(title) > 240:
                raise RequestError(HTTPStatus.BAD_REQUEST, "Текст задачи должен быть от 1 до 240 символов.")
            task = self.db.create_task(user["id"], title)
            return self._json_response(HTTPStatus.CREATED, {"task": task})

        if path == "/api/tasks/completed" and method == "DELETE":
            user = self._require_user(headers)
            removed = self.db.clear_completed_tasks(user["id"])
            return self._json_response(HTTPStatus.OK, {"removed": removed})

        if path.startswith("/api/tasks/"):
            task_id = unquote(path[len("/api/tasks/"):]).strip()
            if not task_id or "/" in task_id:
                raise RequestError(HTTPStatus.NOT_FOUND, "Задача не найдена")

            user = self._require_user(headers)
            if method == "PATCH":
                payload = self._parse_json(headers, body_bytes)
                completed = payload.get("completed")
                title = payload.get("title")
                if completed is None and title is None:
                    raise RequestError(HTTPStatus.BAD_REQUEST, "Укажите поля для обновления")
                if completed is not None and not isinstance(completed, bool):
                    raise RequestError(HTTPStatus.BAD_REQUEST, "Поле completed должно быть булевым")
                if title is not None:
                    if not isinstance(title, str) or not title.strip() or len(title.strip()) > 240:
                        raise RequestError(HTTPStatus.BAD_REQUEST, "Некорректный текст задачи")
                    title = title.strip()

                updated = self.db.update_task(user["id"], task_id, completed=completed, title=title)
                if updated is None:
                    raise RequestError(HTTPStatus.NOT_FOUND, "Задача не найдена")
                return self._json_response(HTTPStatus.OK, {"task": updated})

            if method == "DELETE":
                deleted = self.db.delete_task(user["id"], task_id)
                if not deleted:
                    raise RequestError(HTTPStatus.NOT_FOUND, "Задача не найдена")
                return self._json_response(HTTPStatus.OK, {"deleted": True})

        if path.startswith("/api/"):
            raise RequestError(HTTPStatus.NOT_FOUND, "Маршрут API не найден")

        if method not in {"GET", "HEAD"}:
            raise RequestError(HTTPStatus.METHOD_NOT_ALLOWED, "Метод не поддерживается")

        if path == "/favicon.ico":
            return HTTPStatus.NO_CONTENT, [], b"", "image/x-icon"

        return self._serve_static(path)

    def _serve_static(self, path: str) -> tuple[int, list[tuple[str, str]], bytes, str]:
        decoded = unquote(path)
        rel = "index.html" if decoded in {"", "/"} else decoded.lstrip("/")
        if rel != "index.html" and not rel.startswith(("css/", "js/")):
            raise RequestError(HTTPStatus.NOT_FOUND, "Файл не найден")

        target = (self.settings.static_dir / rel).resolve()
        static_root = self.settings.static_dir.resolve()
        if static_root not in target.parents or not target.is_file():
            raise RequestError(HTTPStatus.NOT_FOUND, "Файл не найден")

        mime = STATIC_MIME_TYPES.get(target.suffix.lower(), "application/octet-stream")
        return HTTPStatus.OK, [], target.read_bytes(), mime
