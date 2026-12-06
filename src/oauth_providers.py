"""OAuth 2.0 / OIDC integration for Google, Microsoft, and Apple Sign-In."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature, encode_dss_signature

SUPPORTED_PROVIDERS = ("google", "microsoft", "apple")


@dataclass
class OAuthIdentity:
    provider: str
    provider_user_id: str
    email: str | None
    name: str | None
    email_verified: bool


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def generate_pkce_pair() -> tuple[str, str]:
    verifier = _b64url_encode(secrets.token_bytes(32))
    challenge = _b64url_encode(hashlib.sha256(verifier.encode("ascii")).digest())
    return verifier, challenge


def provider_status() -> dict[str, bool]:
    return {
        "google": bool(os.getenv("GOOGLE_CLIENT_ID", "").strip() and os.getenv("GOOGLE_CLIENT_SECRET", "").strip()),
        "microsoft": False,
        "apple": False,
    }


def build_callback_url(provider: str, backend_base_url: str) -> str:
    override = os.getenv(f"{provider.upper()}_REDIRECT_URI", "").strip()
    if override:
        return override
    return f"{backend_base_url.rstrip('/')}/api/auth/oauth/{provider}/callback"


def is_safe_redirect_path(path: str) -> bool:
    return bool(path) and path.startswith("/") and not path.startswith("//") and "\\" not in path


def build_authorize_url(
    provider: str,
    state: str,
    code_challenge: str,
    callback_url: str,
    nonce: str = "",
) -> str:
    if provider == "google":
        params = {
            "client_id": os.getenv("GOOGLE_CLIENT_ID", "").strip(),
            "redirect_uri": callback_url,
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "access_type": "online",
            "prompt": "select_account",
        }
        return f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}"

    if provider == "microsoft":
        tenant = os.getenv("MICROSOFT_TENANT_ID", "common").strip() or "common"
        params = {
            "client_id": os.getenv("MICROSOFT_CLIENT_ID", "").strip(),
            "redirect_uri": callback_url,
            "response_type": "code",
            "scope": "openid email profile User.Read",
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "response_mode": "query",
        }
        return f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize?{urlencode(params)}"

    if provider == "apple":
        params = {
            "client_id": os.getenv("APPLE_CLIENT_ID", "").strip(),
            "redirect_uri": callback_url,
            "response_type": "code",
            "scope": "name email",
            "response_mode": "form_post",
            "state": state,
            "nonce": nonce,
        }
        return f"https://appleid.apple.com/auth/authorize?{urlencode(params)}"

    raise ValueError(f"Unsupported OAuth provider: {provider}")


def _decode_jwt_unverified(token: str) -> tuple[dict[str, Any], dict[str, Any]]:
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Invalid JWT structure.")
    header = json.loads(_b64url_decode(parts[0]))
    payload = json.loads(_b64url_decode(parts[1]))
    return header, payload


def _build_apple_client_secret() -> str:
    client_id = os.getenv("APPLE_CLIENT_ID", "").strip()
    team_id = os.getenv("APPLE_TEAM_ID", "").strip()
    key_id = os.getenv("APPLE_KEY_ID", "").strip()
    raw_key = os.getenv("APPLE_PRIVATE_KEY", "").strip().replace("\\n", "\n")

    private_key = serialization.load_pem_private_key(raw_key.encode("utf-8"), password=None)
    if not isinstance(private_key, ec.EllipticCurvePrivateKey):
        raise ValueError("APPLE_PRIVATE_KEY must be an EC private key (.p8).")

    now = int(time.time())
    header = {"alg": "ES256", "kid": key_id, "typ": "JWT"}
    payload = {
        "iss": team_id,
        "iat": now,
        "exp": now + 300,
        "aud": "https://appleid.apple.com",
        "sub": client_id,
    }
    signing_input = f"{_b64url_encode(json.dumps(header).encode())}.{_b64url_encode(json.dumps(payload).encode())}"
    der_sig = private_key.sign(signing_input.encode("ascii"), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der_sig)
    raw_sig = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return f"{signing_input}.{_b64url_encode(raw_sig)}"


def _verify_apple_id_token(id_token: str, expected_aud: str, expected_nonce: str = "") -> dict[str, Any]:
    parts = id_token.split(".")
    if len(parts) != 3:
        raise ValueError("Invalid Apple id_token.")
    header, payload = _decode_jwt_unverified(id_token)
    kid = header.get("kid")

    jwks_res = requests.get("https://appleid.apple.com/auth/keys", timeout=10)
    jwks_res.raise_for_status()
    keys = jwks_res.json().get("keys", [])
    jwk = next((k for k in keys if k.get("kid") == kid), None)
    if not jwk:
        raise ValueError("Unable to find matching Apple public key.")

    n = int.from_bytes(_b64url_decode(jwk["n"]), "big")
    e = int.from_bytes(_b64url_decode(jwk["e"]), "big")
    pub_key = rsa.RSAPublicNumbers(e, n).public_key()
    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    signature = _b64url_decode(parts[2])
    pub_key.verify(signature, signing_input, padding.PKCS1v15(), hashes.SHA256())

    if payload.get("iss") != "https://appleid.apple.com":
        raise ValueError("Invalid Apple id_token issuer.")
    if payload.get("aud") != expected_aud:
        raise ValueError("Invalid Apple id_token audience.")
    if int(payload.get("exp", 0)) < int(time.time()):
        raise ValueError("Apple id_token has expired.")
    if expected_nonce and payload.get("nonce") != expected_nonce:
        raise ValueError("Invalid Apple id_token nonce.")
    return payload


def exchange_code_for_identity(
    provider: str,
    code: str,
    code_verifier: str,
    callback_url: str,
    apple_user_json: str | None = None,
    expected_nonce: str = "",
) -> OAuthIdentity:
    if provider == "google":
        client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
        token_res = requests.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": os.getenv("GOOGLE_CLIENT_SECRET", "").strip(),
                "redirect_uri": callback_url,
                "grant_type": "authorization_code",
                "code_verifier": code_verifier,
            },
            timeout=12,
        )
        token_data = token_res.json()
        if not token_res.ok or "access_token" not in token_data:
            raise ValueError(token_data.get("error_description") or "Google token exchange failed.")

        if token_data.get("id_token"):
            _, claims = _decode_jwt_unverified(token_data["id_token"])
            if claims.get("aud") != client_id:
                raise ValueError("Invalid Google id_token audience.")
            if claims.get("iss") not in ("https://accounts.google.com", "accounts.google.com"):
                raise ValueError("Invalid Google id_token issuer.")
            if int(claims.get("exp", 0)) < int(time.time()):
                raise ValueError("Google id_token has expired.")
            if expected_nonce and claims.get("nonce") != expected_nonce:
                raise ValueError("Invalid Google id_token nonce.")

        info_res = requests.get(
            "https://openidconnect.googleapis.com/v1/userinfo",
            headers={"Authorization": f"Bearer {token_data['access_token']}"},
            timeout=12,
        )
        info = info_res.json()
        if not info_res.ok or not info.get("sub"):
            raise ValueError("Failed to retrieve verified Google profile.")
        return OAuthIdentity(
            provider="google",
            provider_user_id=str(info["sub"]),
            email=info.get("email"),
            name=info.get("name"),
            email_verified=bool(info.get("email_verified", False)),
        )

    if provider == "microsoft":
        tenant = os.getenv("MICROSOFT_TENANT_ID", "common").strip() or "common"
        client_id = os.getenv("MICROSOFT_CLIENT_ID", "").strip()
        token_res = requests.post(
            f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": os.getenv("MICROSOFT_CLIENT_SECRET", "").strip(),
                "redirect_uri": callback_url,
                "grant_type": "authorization_code",
                "code_verifier": code_verifier,
                "scope": "openid email profile User.Read",
            },
            timeout=12,
        )
        token_data = token_res.json()
        if not token_res.ok or "access_token" not in token_data:
            raise ValueError(token_data.get("error_description") or "Microsoft token exchange failed.")

        if token_data.get("id_token"):
            _, claims = _decode_jwt_unverified(token_data["id_token"])
            if claims.get("aud") != client_id:
                raise ValueError("Invalid Microsoft id_token audience.")
            iss = str(claims.get("iss") or "")
            if tenant in ("common", "organizations", "consumers"):
                if not (iss.startswith("https://login.microsoftonline.com/") and iss.endswith("/v2.0")):
                    raise ValueError("Invalid Microsoft id_token issuer.")
            elif iss != f"https://login.microsoftonline.com/{tenant}/v2.0":
                raise ValueError("Invalid Microsoft id_token issuer.")
            if int(claims.get("exp", 0)) < int(time.time()):
                raise ValueError("Microsoft id_token has expired.")
            if expected_nonce and claims.get("nonce") != expected_nonce:
                raise ValueError("Invalid Microsoft id_token nonce.")

        info_res = requests.get(
            "https://graph.microsoft.com/oidc/userinfo",
            headers={"Authorization": f"Bearer {token_data['access_token']}"},
            timeout=12,
        )
        info = info_res.json() if info_res.ok else {}
        if not info.get("sub") and token_data.get("id_token"):
            _, claims = _decode_jwt_unverified(token_data["id_token"])
            info = claims
        sub = info.get("sub") or info.get("oid")
        if not sub:
            raise ValueError("Failed to retrieve Microsoft account identity.")
        email = info.get("email") or info.get("preferred_username") or info.get("upn")
        return OAuthIdentity(
            provider="microsoft",
            provider_user_id=str(sub),
            email=email,
            name=info.get("name"),
            email_verified=bool(email),
        )

    if provider == "apple":
        client_id = os.getenv("APPLE_CLIENT_ID", "").strip()
        client_secret = _build_apple_client_secret()
        token_res = requests.post(
            "https://appleid.apple.com/auth/token",
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "code": code,
                "grant_type": "authorization_code",
                "redirect_uri": callback_url,
            },
            timeout=12,
        )
        token_data = token_res.json()
        if not token_res.ok or "id_token" not in token_data:
            raise ValueError(token_data.get("error_description") or token_data.get("error") or "Apple token exchange failed.")

        claims = _verify_apple_id_token(token_data["id_token"], client_id, expected_nonce=expected_nonce)
        name = None
        if apple_user_json:
            try:
                parsed_user = json.loads(apple_user_json)
                name_obj = parsed_user.get("name") or {}
                parts = [name_obj.get("firstName", ""), name_obj.get("lastName", "")]
                joined = " ".join(p for p in parts if p).strip()
                if joined:
                    name = joined
            except Exception:
                pass
        return OAuthIdentity(
            provider="apple",
            provider_user_id=str(claims["sub"]),
            email=claims.get("email"),
            name=name,
            email_verified=str(claims.get("email_verified", "true")).lower() == "true",
        )

    raise ValueError(f"Unsupported OAuth provider: {provider}")
