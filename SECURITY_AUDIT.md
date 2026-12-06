# ProofForge Security Audit

**Audit Date:** 2026-12-06  
**Scope:** Flask API (`server.py`), Auth Store (`src/auth_db.py`), OAuth (`src/oauth_providers.py`), Email (`src/email_service.py`), React Frontend (`frontend/src/`), Environment Config (`.env.example`, `.gitignore`).

---

## 1. Controls Implemented & Verified

| Control | Implementation | Verification |
| :--- | :--- | :--- |
| **Endpoint Authentication** | `_current_user()` enforced on `/api/dashboard`, `/api/pipeline/status`, `/api/tasks/<id>/zip`, `/api/reports/*`, `/api/verify-ledger`, `/api/pipeline/run`, `/api/auth/profile` | `tests/test_server_api.py` confirms `401` on all unauthenticated calls |
| **Server-Side Session Revocation** | `user_sessions` table in SQLite; `logout` revokes `sid`; `reset-password` revokes all sessions for user | Tested in `test_auth_login_logout_and_register_flow` and `test_forgot_and_reset_password_flow` |
| **CSRF Protection** | Per-session `csrf_token` validated via `secrets.compare_digest` against `X-CSRF-Token` header on state-changing authenticated endpoints | Missing CSRF header returns `403` in `test_server_api.py` |
| **Password Policy & Hashing** | Werkzeug `scrypt` hashing; `validate_password_strength` requires `>= 12` chars with upper, lower, digit, and special character | Weak passwords rejected (`400`); strong passwords succeed |
| **No Default Admin Credentials** | Removed automatic `admin@proofforge.local` / `proofforge` seed; added `python server.py bootstrap-admin` and env-gated bootstrap | Verified in `server.py` and `.env.example` |
| **Production Secret Enforcement** | `PROOFFORGE_ENV=production` raises `RuntimeError` if `PROOFFORGE_SECRET_KEY` is missing or `< 32` chars; sets `SESSION_COOKIE_SECURE=True` | Verified in `server.py` |
| **OTP & Reset Token Hygiene** | 6-digit OTPs and reset tokens stored as SHA-256 hashes only; 5-min / 15-min TTL; max 5 attempts; 45s resend cooldown; rate-limited | Tested in `test_otp_expiration_and_resend_cooldown` and `test_forgot_and_reset_password_flow` |
| **Reset Link Origin Safety** | Reset links built strictly from configured `FRONTEND_URL`, ignoring incoming `Origin` header | Tested with `Origin: https://evil.example.com` in `test_forgot_and_reset_password_flow` |
| **OAuth Security** | `state` CSRF validation, PKCE `S256`, `nonce` validation, Apple RS256 JWKS verification, `is_safe_redirect_path` blocking `//` open redirects, verified-email check before linking | Tested in `test_oauth_start_and_callback_flow` (mocked provider token exchange) |
| **Secret & DB Exclusion** | `.env` and `data/` (SQLite auth DB) excluded in `.gitignore`; no secrets in repo | Verified in `.gitignore` and `.env.example` |

## 2. Remaining Deployment Requirements
1. Set `PROOFFORGE_ENV=production` and a 32+ character `PROOFFORGE_SECRET_KEY` behind HTTPS in production.
2. Run `python server.py bootstrap-admin` (or set `PROOFFORGE_BOOTSTRAP_ADMIN_EMAIL` / `PROOFFORGE_BOOTSTRAP_ADMIN_PASSWORD`) to create the initial admin account.
3. Configure `SMTP_*` and OAuth client credentials in `.env` for live email delivery and social sign-in.
