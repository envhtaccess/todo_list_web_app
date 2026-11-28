from __future__ import annotations

import http.cookiejar
import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from wsgiref.simple_server import WSGIRequestHandler, make_server

from todo_app.app import TodoApplication
from todo_app.config import Settings
from todo_app.security import AuthRateLimiter, JWTError, decode_jwt, encode_jwt, hash_password, verify_password


class _SilentHandler(WSGIRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


class SecurityTests(unittest.TestCase):
    def test_password_hash_and_verify(self) -> None:
        stored = hash_password("secret-pass-123")
        self.assertTrue(stored.startswith("scrypt$"))
        self.assertTrue(verify_password("secret-pass-123", stored))
        self.assertFalse(verify_password("wrong-pass", stored))

    def test_jwt_encode_decode_and_tampering(self) -> None:
        secret = "test-secret-key"
        token = encode_jwt(user_id=42, username="alice", secret=secret, ttl_seconds=3600, now=1_700_000_000)
        claims = decode_jwt(token, secret, now=1_700_000_100)
        self.assertEqual(claims["sub"], "42")
        self.assertEqual(claims["username"], "alice")

        # Expired token
        with self.assertRaises(JWTError):
            decode_jwt(token, secret, now=1_700_003_601)

        # Wrong secret
        with self.assertRaises(JWTError):
            decode_jwt(token, "other-secret", now=1_700_000_100)

        # Tampered payload
        header, payload, sig = token.split(".")
        tampered = f"{header}.{payload[:-2]}AA.{sig}"
        with self.assertRaises(JWTError):
            decode_jwt(tampered, secret, now=1_700_000_100)

    def test_rate_limiter_enforces_window_and_recovers(self) -> None:
        limiter = AuthRateLimiter(max_attempts=2, window_seconds=60)
        self.assertEqual(limiter.check("1.2.3.4", now=100.0), (True, 0))
        self.assertEqual(limiter.check("1.2.3.4", now=101.0), (True, 0))
        allowed, retry_after = limiter.check("1.2.3.4", now=102.0)
        self.assertFalse(allowed)
        self.assertEqual(retry_after, 58)
        self.assertEqual(limiter.check("1.2.3.4", now=161.0), (True, 0))


class ServerIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        static_dir = Path(__file__).resolve().parent.parent
        settings = Settings(
            host="127.0.0.1",
            port=0,
            db_path=Path(self.tmpdir.name) / "test.db",
            jwt_secret="integration-test-jwt-secret",
            jwt_ttl_seconds=3600,
            cookie_secure=False,
            static_dir=static_dir,
        )
        self.app = TodoApplication(settings)
        self.httpd = make_server("127.0.0.1", 0, self.app, handler_class=_SilentHandler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        self.tmpdir.cleanup()

    def _make_client(self) -> urllib.request.OpenerDirector:
        jar = http.cookiejar.CookieJar()
        return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def _request(
        self,
        opener: urllib.request.OpenerDirector,
        method: str,
        path: str,
        body: dict | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict]:
        data = None if body is None else json.dumps(body).encode("utf-8")
        req_headers = {"Content-Type": "application/json", **(headers or {})}
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            headers=req_headers,
            method=method,
        )
        try:
            with opener.open(req) as resp:
                raw = resp.read().decode("utf-8")
                return resp.status, json.loads(raw) if raw else {}
        except urllib.error.HTTPError as err:
            with err:
                raw = err.read().decode("utf-8")
                return err.code, json.loads(raw) if raw else {}

    def test_multi_user_isolation_and_jwt_sessions(self) -> None:
        alice = self._make_client()
        bob = self._make_client()

        # Unauthenticated requests are rejected
        status, _ = self._request(alice, "GET", "/api/tasks")
        self.assertEqual(status, 401)

        # Register Alice (JWT cookie set automatically)
        status, reg_alice = self._request(
            alice, "POST", "/api/auth/register", {"username": "alice", "password": "password123"}
        )
        self.assertEqual(status, 201)
        self.assertEqual(reg_alice["user"]["username"], "alice")
        self.assertTrue(reg_alice["token"])

        # Duplicate registration (case-insensitive) fails
        status, _ = self._request(
            bob, "POST", "/api/auth/register", {"username": "Alice", "password": "password123"}
        )
        self.assertEqual(status, 409)

        # Register Bob
        status, reg_bob = self._request(
            bob, "POST", "/api/auth/register", {"username": "bob", "password": "password456"}
        )
        self.assertEqual(status, 201)

        # Alice creates two tasks
        status, t1 = self._request(alice, "POST", "/api/tasks", {"title": "Задача Алисы 1"})
        self.assertEqual(status, 201)
        status, t2 = self._request(alice, "POST", "/api/tasks", {"title": "Задача Алисы 2"})
        self.assertEqual(status, 201)

        # Bob creates one task and cannot see or modify Alice's tasks
        status, _ = self._request(bob, "POST", "/api/tasks", {"title": "Задача Боба"})
        self.assertEqual(status, 201)

        status, bob_list = self._request(bob, "GET", "/api/tasks")
        self.assertEqual(status, 200)
        self.assertEqual([t["title"] for t in bob_list["tasks"]], ["Задача Боба"])

        # Cross-account IDOR attempt blocked
        status, _ = self._request(bob, "PATCH", f"/api/tasks/{t1['task']['id']}", {"completed": True})
        self.assertEqual(status, 404)
        status, _ = self._request(bob, "DELETE", f"/api/tasks/{t1['task']['id']}")
        self.assertEqual(status, 404)

        # Alice toggles and clears completed
        status, patched = self._request(
            alice, "PATCH", f"/api/tasks/{t1['task']['id']}", {"completed": True}
        )
        self.assertEqual(status, 200)
        self.assertTrue(patched["task"]["completed"])

        status, cleared = self._request(alice, "DELETE", "/api/tasks/completed")
        self.assertEqual(status, 200)
        self.assertEqual(cleared["removed"], 1)

        # Bearer token works independently of cookies
        bearer_client = urllib.request.build_opener()
        status, me = self._request(
            bearer_client,
            "GET",
            "/api/auth/me",
            headers={"Authorization": f"Bearer {reg_alice['token']}"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(me["user"]["username"], "alice")

        # Logout revokes both cookie session AND Bearer JWT server-side
        status, _ = self._request(alice, "POST", "/api/auth/logout", {})
        self.assertEqual(status, 200)
        status, _ = self._request(alice, "GET", "/api/auth/me")
        self.assertEqual(status, 401)
        status, _ = self._request(
            bearer_client,
            "GET",
            "/api/auth/me",
            headers={"Authorization": f"Bearer {reg_alice['token']}"},
        )
        self.assertEqual(status, 401)

        # Login restores session and remaining task
        status, _ = self._request(
            alice, "POST", "/api/auth/login", {"username": "alice", "password": "password123"}
        )
        self.assertEqual(status, 200)
        status, alice_list = self._request(alice, "GET", "/api/tasks")
        self.assertEqual([t["id"] for t in alice_list["tasks"]], [t2["task"]["id"]])

    def test_csrf_origin_content_type_and_empty_patch_rejected(self) -> None:
        client = self._make_client()
        status, reg = self._request(
            client, "POST", "/api/auth/register", {"username": "carol", "password": "password123"}
        )
        self.assertEqual(status, 201)
        status, created = self._request(client, "POST", "/api/tasks", {"title": "Задача"})
        self.assertEqual(status, 201)

        # Cross-origin mutation rejected
        status, _ = self._request(
            client,
            "POST",
            "/api/tasks",
            {"title": "CSRF"},
            headers={"Origin": "https://evil.example"},
        )
        self.assertEqual(status, 403)

        # Wrong Content-Type rejected
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/tasks",
            data=b"title=test",
            headers={"Content-Type": "text/plain"},
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            client.open(req)
        self.assertEqual(ctx.exception.code, 415)
        ctx.exception.close()

        # Empty PATCH body rejected
        status, _ = self._request(client, "PATCH", f"/api/tasks/{created['task']['id']}", {})
        self.assertEqual(status, 400)

    def test_static_whitelist_blocks_sensitive_files(self) -> None:
        client = self._make_client()
        for blocked in ("/server.py", "/.env", "/todo_app/config.py", "/../README.md"):
            req = urllib.request.Request(f"http://127.0.0.1:{self.port}{blocked}", method="GET")
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                client.open(req)
            self.assertEqual(ctx.exception.code, 404)
            ctx.exception.close()

        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/", method="GET")
        with client.open(req) as resp:
            self.assertEqual(resp.status, 200)
            body = resp.read().decode("utf-8")
            self.assertIn("Список задач", body)
            self.assertNotIn("Сессия JWT", body)

        # Empty PATH_INFO also serves index.html cleanly
        captured: list[str] = []
        raw_chunks = self.app(
            {"REQUEST_METHOD": "GET", "PATH_INFO": ""},
            lambda status, headers: captured.append(status),
        )
        self.assertTrue(captured[0].startswith("200 "))
        self.assertIn("Список задач", b"".join(raw_chunks).decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
