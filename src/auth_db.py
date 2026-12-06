"""SQLite authentication store and versioned migrations for ProofForge."""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from werkzeug.security import check_password_hash, generate_password_hash

OTP_TTL_SECONDS = 300  # 5 minutes
OTP_RESEND_COOLDOWN_SECONDS = 45
OTP_MAX_ATTEMPTS = 5
RESET_TOKEN_TTL_SECONDS = 900  # 15 minutes
SESSION_TTL_EPHEMERAL_SECONDS = 86400  # 24 hours
SESSION_TTL_REMEMBER_SECONDS = 86400 * 30  # 30 days
MIN_PASSWORD_LENGTH = 12


def validate_password_strength(password: str) -> str | None:
    """Enforce consistent password complexity across registration, change, reset, and bootstrap."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if not re.search(r"[A-Z]", password):
        return "Password must include at least one uppercase letter."
    if not re.search(r"[a-z]", password):
        return "Password must include at least one lowercase letter."
    if not re.search(r"\d", password):
        return "Password must include at least one digit."
    if not re.search(r"[^A-Za-z0-9]", password):
        return "Password must include at least one special character."
    return None


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def hash_secret(value: str) -> str:
    """Return SHA-256 hex digest of an OTP or reset token."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    """Hash a user password using Werkzeug scrypt."""
    return generate_password_hash(password, method="scrypt")


def verify_password(password_hash: str | None, password: str) -> bool:
    """Verify a password against its stored hash."""
    if not password_hash:
        return False
    return check_password_hash(password_hash, password)


class AuthStore:
    """Thread-safe SQLite store for users, OTPs, reset tokens, OAuth identities, and sessions."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._run_migrations()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _run_migrations(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    applied_at TEXT NOT NULL
                )
                """
            )
            applied = {
                row["version"]
                for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
            }
            if 1 not in applied:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS users (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        email TEXT NOT NULL UNIQUE,
                        name TEXT NOT NULL,
                        password_hash TEXT,
                        plan TEXT NOT NULL DEFAULT 'Free',
                        email_verified INTEGER NOT NULL DEFAULT 0,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS email_otps (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        email TEXT NOT NULL,
                        purpose TEXT NOT NULL,
                        otp_hash TEXT NOT NULL,
                        expires_at REAL NOT NULL,
                        attempts INTEGER NOT NULL DEFAULT 0,
                        max_attempts INTEGER NOT NULL DEFAULT 5,
                        used INTEGER NOT NULL DEFAULT 0,
                        created_at REAL NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_email_otps_lookup
                        ON email_otps (email, purpose, used);

                    CREATE TABLE IF NOT EXISTS password_reset_tokens (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        email TEXT NOT NULL,
                        token_hash TEXT NOT NULL UNIQUE,
                        expires_at REAL NOT NULL,
                        used INTEGER NOT NULL DEFAULT 0,
                        created_at REAL NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS oauth_identities (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        provider TEXT NOT NULL,
                        provider_user_id TEXT NOT NULL,
                        email TEXT,
                        created_at TEXT NOT NULL,
                        UNIQUE(provider, provider_user_id)
                    );

                    CREATE TABLE IF NOT EXISTS user_sessions (
                        session_id TEXT PRIMARY KEY,
                        user_email TEXT NOT NULL,
                        created_at REAL NOT NULL,
                        expires_at REAL NOT NULL,
                        revoked INTEGER NOT NULL DEFAULT 0
                    );

                    CREATE TABLE IF NOT EXISTS rate_limits (
                        key TEXT PRIMARY KEY,
                        count INTEGER NOT NULL,
                        window_start REAL NOT NULL
                    );
                    """
                )
                conn.execute(
                    "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                    (1, "001_initial_auth_schema", _utc_iso()),
                )

    def ensure_seed_user(self, email: str, name: str, password: str) -> None:
        cleaned = email.strip().lower()
        now = _utc_iso()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT id FROM users WHERE email = ?", (cleaned,)).fetchone()
            if not row:
                conn.execute(
                    """
                    INSERT INTO users (email, name, password_hash, plan, email_verified, created_at, updated_at)
                    VALUES (?, ?, ?, 'Free', 1, ?, ?)
                    """,
                    (cleaned, name[:80], hash_password(password), now, now),
                )

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        cleaned = email.strip().lower()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE email = ?", (cleaned,)).fetchone()
            return dict(row) if row else None

    def public_user(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "email": row["email"],
            "name": row["name"],
            "plan": row.get("plan") or "Free",
            "email_verified": bool(row.get("email_verified")),
        }

    def create_pending_user(self, email: str, name: str, password: str) -> tuple[dict[str, Any] | None, str | None]:
        cleaned = email.strip().lower()
        now = _utc_iso()
        with self._lock, self._connect() as conn:
            existing = conn.execute("SELECT * FROM users WHERE email = ?", (cleaned,)).fetchone()
            if existing:
                if existing["email_verified"]:
                    return None, "An account with this email already exists."
                # Update unverified pending registration so user can complete verification
                conn.execute(
                    """
                    UPDATE users
                    SET name = ?, password_hash = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (name[:80], hash_password(password), now, existing["id"]),
                )
                updated = conn.execute("SELECT * FROM users WHERE id = ?", (existing["id"],)).fetchone()
                return dict(updated), None

            cur = conn.execute(
                """
                INSERT INTO users (email, name, password_hash, plan, email_verified, created_at, updated_at)
                VALUES (?, ?, ?, 'Free', 0, ?, ?)
                """,
                (cleaned, name[:80], hash_password(password), now, now),
            )
            created = conn.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(created), None

    def update_profile(
        self,
        email: str,
        new_name: str | None = None,
        current_password: str | None = None,
        new_password: str | None = None,
    ) -> tuple[dict[str, Any] | None, dict[str, str] | None, int]:
        cleaned = email.strip().lower()
        now = _utc_iso()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE email = ?", (cleaned,)).fetchone()
            if not row:
                return None, {"error": "User account not found."}, 404

            name_val = row["name"]
            pw_hash_val = row["password_hash"]

            if new_name is not None:
                stripped = new_name.strip()
                if not stripped:
                    return None, {"field": "name", "error": "Display name cannot be empty."}, 400
                name_val = stripped[:80]

            if new_password is not None and new_password != "":
                if pw_hash_val and (not current_password or not verify_password(pw_hash_val, current_password)):
                    return None, {"field": "current_password", "error": "Current password is incorrect."}, 400
                pw_err = validate_password_strength(new_password)
                if pw_err:
                    return None, {"field": "new_password", "error": pw_err}, 400
                pw_hash_val = hash_password(new_password)

            conn.execute(
                "UPDATE users SET name = ?, password_hash = ?, updated_at = ? WHERE id = ?",
                (name_val, pw_hash_val, now, row["id"]),
            )
            updated = conn.execute("SELECT * FROM users WHERE id = ?", (row["id"],)).fetchone()
            return dict(updated), None, 200

    # ---------- Rate Limiting ----------
    def check_rate_limit(self, key: str, max_requests: int, window_seconds: int) -> tuple[bool, int]:
        now = time.time()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT count, window_start FROM rate_limits WHERE key = ?", (key,)).fetchone()
            if not row or (now - row["window_start"]) >= window_seconds:
                conn.execute(
                    """
                    INSERT INTO rate_limits (key, count, window_start)
                    VALUES (?, 1, ?)
                    ON CONFLICT(key) DO UPDATE SET count = 1, window_start = excluded.window_start
                    """,
                    (key, now),
                )
                return True, 0
            if row["count"] >= max_requests:
                retry_after = max(1, int(window_seconds - (now - row["window_start"])))
                return False, retry_after
            conn.execute("UPDATE rate_limits SET count = count + 1 WHERE key = ?", (key,))
            return True, 0

    # ---------- Email OTP ----------
    def create_otp(
        self,
        email: str,
        purpose: str,
        enforce_cooldown: bool = False,
        cooldown_seconds: int = OTP_RESEND_COOLDOWN_SECONDS,
    ) -> tuple[str | None, int]:
        """Invalidate previous OTPs and issue a new 6-digit OTP. Returns (otp, retry_after_seconds)."""
        cleaned = email.strip().lower()
        now = time.time()
        with self._lock, self._connect() as conn:
            if enforce_cooldown:
                latest = conn.execute(
                    """
                    SELECT created_at FROM email_otps
                    WHERE email = ? AND purpose = ?
                    ORDER BY id DESC LIMIT 1
                    """,
                    (cleaned, purpose),
                ).fetchone()
                if latest and (now - latest["created_at"]) < cooldown_seconds:
                    wait = max(1, int(cooldown_seconds - (now - latest["created_at"])))
                    return None, wait

            conn.execute(
                "UPDATE email_otps SET used = 1 WHERE email = ? AND purpose = ? AND used = 0",
                (cleaned, purpose),
            )
            otp_code = f"{secrets.randbelow(1_000_000):06d}"
            conn.execute(
                """
                INSERT INTO email_otps (email, purpose, otp_hash, expires_at, attempts, max_attempts, used, created_at)
                VALUES (?, ?, ?, ?, 0, ?, 0, ?)
                """,
                (cleaned, purpose, hash_secret(otp_code), now + OTP_TTL_SECONDS, OTP_MAX_ATTEMPTS, now),
            )
            return otp_code, 0

    def verify_otp(self, email: str, purpose: str, otp_code: str) -> tuple[bool, str | None]:
        cleaned = email.strip().lower()
        code = otp_code.strip()
        if len(code) != 6 or not code.isdigit():
            return False, "Enter a valid 6-digit verification code."

        now = time.time()
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM email_otps
                WHERE email = ? AND purpose = ? AND used = 0
                ORDER BY id DESC LIMIT 1
                """,
                (cleaned, purpose),
            ).fetchone()
            if not row:
                return False, "No active verification code found. Please request a new code."
            if row["expires_at"] < now:
                conn.execute("UPDATE email_otps SET used = 1 WHERE id = ?", (row["id"],))
                return False, "Verification code has expired. Please request a new code."
            if row["attempts"] >= row["max_attempts"]:
                conn.execute("UPDATE email_otps SET used = 1 WHERE id = ?", (row["id"],))
                return False, "Too many incorrect attempts. Please request a new verification code."

            if hash_secret(code) != row["otp_hash"]:
                new_attempts = row["attempts"] + 1
                mark_used = 1 if new_attempts >= row["max_attempts"] else 0
                conn.execute(
                    "UPDATE email_otps SET attempts = ?, used = ? WHERE id = ?",
                    (new_attempts, mark_used, row["id"]),
                )
                remaining = max(0, row["max_attempts"] - new_attempts)
                if remaining == 0:
                    return False, "Too many incorrect attempts. Please request a new verification code."
                return False, f"Incorrect verification code. {remaining} attempt(s) remaining."

            conn.execute("UPDATE email_otps SET used = 1 WHERE id = ?", (row["id"],))
            if purpose == "register":
                conn.execute(
                    "UPDATE users SET email_verified = 1, updated_at = ? WHERE email = ?",
                    (_utc_iso(), cleaned),
                )
            return True, None

    # ---------- Password Reset Tokens ----------
    def create_reset_token(self, email: str) -> str:
        cleaned = email.strip().lower()
        now = time.time()
        raw_token = secrets.token_urlsafe(32)
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE password_reset_tokens SET used = 1 WHERE email = ? AND used = 0",
                (cleaned,),
            )
            conn.execute(
                """
                INSERT INTO password_reset_tokens (email, token_hash, expires_at, used, created_at)
                VALUES (?, ?, ?, 0, ?)
                """,
                (cleaned, hash_secret(raw_token), now + RESET_TOKEN_TTL_SECONDS, now),
            )
        return raw_token

    def consume_reset_token_and_set_password(self, raw_token: str, new_password: str) -> tuple[str | None, str | None]:
        """Validate single-use reset token, update password, and revoke existing sessions."""
        token_hash = hash_secret(raw_token.strip())
        now = time.time()
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM password_reset_tokens WHERE token_hash = ?",
                (token_hash,),
            ).fetchone()
            if not row or row["used"] or row["expires_at"] < now:
                return None, "Reset token is invalid or has expired."

            user_row = conn.execute("SELECT * FROM users WHERE email = ?", (row["email"],)).fetchone()
            if not user_row:
                return None, "Reset token is invalid or has expired."

            conn.execute(
                "UPDATE users SET password_hash = ?, email_verified = 1, updated_at = ? WHERE id = ?",
                (hash_password(new_password), _utc_iso(), user_row["id"]),
            )
            conn.execute("UPDATE password_reset_tokens SET used = 1 WHERE id = ?", (row["id"],))
            conn.execute("UPDATE user_sessions SET revoked = 1 WHERE user_email = ?", (row["email"],))
            return row["email"], None

    def set_password_for_verified_reset(self, email: str, new_password: str) -> bool:
        cleaned = email.strip().lower()
        with self._lock, self._connect() as conn:
            user_row = conn.execute("SELECT id FROM users WHERE email = ?", (cleaned,)).fetchone()
            if not user_row:
                return False
            conn.execute(
                "UPDATE users SET password_hash = ?, email_verified = 1, updated_at = ? WHERE id = ?",
                (hash_password(new_password), _utc_iso(), user_row["id"]),
            )
            conn.execute("UPDATE user_sessions SET revoked = 1 WHERE user_email = ?", (cleaned,))
            return True

    # ---------- OAuth Identities ----------
    def upsert_oauth_user(
        self,
        provider: str,
        provider_user_id: str,
        email: str | None,
        name: str | None,
        email_verified: bool,
    ) -> tuple[dict[str, Any] | None, bool, str | None]:
        """Authenticate or safely link/create an OAuth user.

        Returns (user_dict, is_new_user, error_message).
        """
        cleaned_email = email.strip().lower() if email else ""
        now = _utc_iso()
        with self._lock, self._connect() as conn:
            ident = conn.execute(
                "SELECT * FROM oauth_identities WHERE provider = ? AND provider_user_id = ?",
                (provider, provider_user_id),
            ).fetchone()
            if ident:
                user_row = conn.execute("SELECT * FROM users WHERE id = ?", (ident["user_id"],)).fetchone()
                if user_row:
                    return dict(user_row), False, None

            if not cleaned_email:
                return None, False, f"{provider.title()} did not return an email address for this account."

            existing = conn.execute("SELECT * FROM users WHERE email = ?", (cleaned_email,)).fetchone()
            if existing:
                if not email_verified:
                    return None, False, "Cannot link unverified OAuth email to an existing account."
                conn.execute(
                    """
                    INSERT INTO oauth_identities (user_id, provider, provider_user_id, email, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (existing["id"], provider, provider_user_id, cleaned_email, now),
                )
                if not existing["email_verified"]:
                    conn.execute(
                        "UPDATE users SET email_verified = 1, updated_at = ? WHERE id = ?",
                        (now, existing["id"]),
                    )
                updated = conn.execute("SELECT * FROM users WHERE id = ?", (existing["id"],)).fetchone()
                return dict(updated), False, None

            display_name = (name or cleaned_email.split("@")[0])[:80]
            cur = conn.execute(
                """
                INSERT INTO users (email, name, password_hash, plan, email_verified, created_at, updated_at)
                VALUES (?, ?, NULL, 'Free', ?, ?, ?)
                """,
                (cleaned_email, display_name, 1 if email_verified else 1, now, now),
            )
            user_id = cur.lastrowid
            conn.execute(
                """
                INSERT INTO oauth_identities (user_id, provider, provider_user_id, email, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (user_id, provider, provider_user_id, cleaned_email, now),
            )
            created = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return dict(created), True, None

    # ---------- Server-Side Sessions ----------
    def create_session(self, email: str, remember_me: bool = False) -> str:
        sid = secrets.token_urlsafe(24)
        now = time.time()
        ttl = SESSION_TTL_REMEMBER_SECONDS if remember_me else SESSION_TTL_EPHEMERAL_SECONDS
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO user_sessions (session_id, user_email, created_at, expires_at, revoked)
                VALUES (?, ?, ?, ?, 0)
                """,
                (sid, email.strip().lower(), now, now + ttl),
            )
        return sid

    def is_session_valid(self, sid: str | None) -> bool:
        if not sid:
            return False
        now = time.time()
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT expires_at, revoked FROM user_sessions WHERE session_id = ?",
                (sid,),
            ).fetchone()
            return bool(row and not row["revoked"] and row["expires_at"] >= now)

    def revoke_session(self, sid: str | None) -> None:
        if not sid:
            return
        with self._lock, self._connect() as conn:
            conn.execute("UPDATE user_sessions SET revoked = 1 WHERE session_id = ?", (sid,))
