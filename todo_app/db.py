from __future__ import annotations

import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from todo_app.security import hash_password, verify_password


class DuplicateUsernameError(ValueError):
    """Raised when attempting to register an already existing username."""


class Database:
    """SQLite persistence layer for users and their isolated task lists."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL,
                    username_lower TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    completed INTEGER NOT NULL DEFAULT 0,
                    created_at INTEGER NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_tasks_user_created
                    ON tasks(user_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS revoked_tokens (
                    jti TEXT PRIMARY KEY,
                    exp INTEGER NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_revoked_tokens_exp
                    ON revoked_tokens(exp);
                """
            )

    def revoke_token(self, jti: str, exp: int) -> None:
        now = int(time.time())
        with self._connect() as conn:
            conn.execute("DELETE FROM revoked_tokens WHERE exp <= ?", (now,))
            conn.execute(
                "INSERT OR IGNORE INTO revoked_tokens (jti, exp) VALUES (?, ?)",
                (jti, int(exp)),
            )

    def is_token_revoked(self, jti: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM revoked_tokens WHERE jti = ? LIMIT 1",
                (jti,),
            ).fetchone()
        return row is not None

    def create_user(self, username: str, password: str) -> dict:
        now_ms = int(time.time() * 1000)
        pw_hash = hash_password(password)
        username_lower = username.lower()

        with self._connect() as conn:
            try:
                cursor = conn.execute(
                    """
                    INSERT INTO users (username, username_lower, password_hash, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (username, username_lower, pw_hash, now_ms),
                )
            except sqlite3.IntegrityError as exc:
                raise DuplicateUsernameError("Username already exists") from exc

            user_id = int(cursor.lastrowid)
            return {
                "id": user_id,
                "username": username,
                "createdAt": now_ms,
            }

    def authenticate_user(self, username: str, password: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, username, password_hash, created_at
                FROM users
                WHERE username_lower = ?
                """,
                (username.lower(),),
            ).fetchone()

        if row is None or not verify_password(password, row["password_hash"]):
            return None

        return {
            "id": int(row["id"]),
            "username": row["username"],
            "createdAt": int(row["created_at"]),
        }

    def get_user_by_id(self, user_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, username, created_at FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()

        if row is None:
            return None

        return {
            "id": int(row["id"]),
            "username": row["username"],
            "createdAt": int(row["created_at"]),
        }

    def list_tasks(self, user_id: int) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, title, completed, created_at
                FROM tasks
                WHERE user_id = ?
                ORDER BY created_at DESC, rowid DESC
                """,
                (user_id,),
            ).fetchall()

        return [
            {
                "id": row["id"],
                "title": row["title"],
                "completed": bool(row["completed"]),
                "createdAt": int(row["created_at"]),
            }
            for row in rows
        ]

    def create_task(self, user_id: int, title: str) -> dict:
        task_id = str(uuid.uuid4())
        now_ms = int(time.time() * 1000)

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tasks (id, user_id, title, completed, created_at)
                VALUES (?, ?, ?, 0, ?)
                """,
                (task_id, user_id, title, now_ms),
            )

        return {
            "id": task_id,
            "title": title,
            "completed": False,
            "createdAt": now_ms,
        }

    def update_task(
        self,
        user_id: int,
        task_id: str,
        *,
        completed: bool | None = None,
        title: str | None = None,
    ) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, title, completed, created_at FROM tasks WHERE id = ? AND user_id = ?",
                (task_id, user_id),
            ).fetchone()
            if row is None:
                return None

            next_completed = bool(row["completed"]) if completed is None else bool(completed)
            next_title = row["title"] if title is None else title

            conn.execute(
                "UPDATE tasks SET completed = ?, title = ? WHERE id = ? AND user_id = ?",
                (1 if next_completed else 0, next_title, task_id, user_id),
            )

            return {
                "id": row["id"],
                "title": next_title,
                "completed": next_completed,
                "createdAt": int(row["created_at"]),
            }

    def delete_task(self, user_id: int, task_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM tasks WHERE id = ? AND user_id = ?",
                (task_id, user_id),
            )
            return cursor.rowcount > 0

    def clear_completed_tasks(self, user_id: int) -> int:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM tasks WHERE user_id = ? AND completed = 1",
                (user_id,),
            )
            return int(cursor.rowcount)
