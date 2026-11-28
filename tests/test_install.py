from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from install import generate_deploy_configs, parse_args, write_env_file
from todo_app.config import load_settings


class InstallerTests(unittest.TestCase):
    def test_secure_cookies_are_default_and_can_be_disabled_explicitly(self) -> None:
        with patch("sys.argv", ["install.py"]):
            args = parse_args()
        self.assertTrue(args.secure_cookies)

        with patch("sys.argv", ["install.py", "--insecure-cookies"]):
            args = parse_args()
        self.assertFalse(args.secure_cookies)

        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            write_env_file(
                env_path,
                host="0.0.0.0",
                port=8000,
                secure_cookies=True,
                force=False,
            )
            self.assertIn("TODO_COOKIE_SECURE=true", env_path.read_text(encoding="utf-8"))

    def test_generated_nginx_config_requires_tls_for_app_traffic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            deploy_dir = Path(tmp) / "deploy"
            _, nginx_path = generate_deploy_configs(
                deploy_dir,
                port=8000,
                domain="todo.example.com",
                service_user="todo",
            )
            bootstrap_config = nginx_path.read_text(encoding="utf-8")
            self.assertIn("location / { return 404; }", bootstrap_config)
            self.assertNotIn("proxy_pass", bootstrap_config)

            generate_deploy_configs(
                deploy_dir,
                port=8000,
                domain="todo.example.com",
                service_user="todo",
                https=True,
            )
            https_config = nginx_path.read_text(encoding="utf-8")
            self.assertIn("return 301 https://todo.example.com$request_uri;", https_config)
            self.assertIn("listen 443 ssl;", https_config)
            self.assertIn(
                "ssl_certificate_key /etc/letsencrypt/live/todo.example.com/privkey.pem;",
                https_config,
            )
            self.assertIn("proxy_pass http://127.0.0.1:8000;", https_config)

    def test_cookie_security_defaults_to_secure_off_loopback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            env_path = Path(tmp) / "missing.env"
            local = load_settings(env_file=env_path, host="127.0.0.1", db_path=Path(tmp) / "local.db")
            public = load_settings(env_file=env_path, host="0.0.0.0", db_path=Path(tmp) / "public.db")
            ipv6_loopback = load_settings(env_file=env_path, host="::1", db_path=Path(tmp) / "ipv6.db")

        self.assertFalse(local.cookie_secure)
        self.assertTrue(public.cookie_secure)
        self.assertFalse(ipv6_loopback.cookie_secure)


if __name__ == "__main__":
    unittest.main()
