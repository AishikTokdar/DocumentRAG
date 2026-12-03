"""Bind document sessions to identities supplied by an authenticated gateway."""

import hmac
from uuid import UUID

from fastapi import HTTPException, Request
from pydantic import SecretStr

from ..config import get_settings


def gateway_user(request: Request, secret: SecretStr) -> str | None:
    supplied_secret = request.headers.get("X-DocumentRAG-Gateway-Secret", "").encode()
    user = request.headers.get("X-DocumentRAG-User", "").strip()
    if hmac.compare_digest(supplied_secret, secret.get_secret_value().encode()) and user.isprintable() and len(user) <= 255:
        return user
    return None


def workspace_session_id(request: Request, browser_id: str) -> str:
    secret = get_settings().workspace_gateway_secret
    if secret is None:
        return browser_id
    user = gateway_user(request, secret)
    if user is None:
        raise HTTPException(401, "Sign in to access this document workspace.")

    scope = b"documentrag-workspace-v1\x00" + user.encode() + b"\x00" + UUID(browser_id).bytes
    digest = hmac.digest(secret.get_secret_value().encode(), scope, "sha256")
    return str(UUID(bytes=digest[:16], version=4))
