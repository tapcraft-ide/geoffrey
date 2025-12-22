"""Security helpers for OIDC/passkey protected FastAPI app."""
from __future__ import annotations

import functools
import hmac
import os
from dataclasses import dataclass
from hashlib import sha256
from typing import Callable, Optional

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer


http_bearer = HTTPBearer(auto_error=False)


@dataclass
class Session:
    user: str
    role: str
    scope: dict


async def get_session(request: Request, creds: Optional[HTTPAuthorizationCredentials] = Depends(http_bearer)) -> Session:
    """Placeholder session retrieval.

    In production integrate with OIDC or WebAuthn. For now we support a
    simple header-based stub suitable for local development.
    """

    if creds is None:
        raise HTTPException(status_code=401, detail="Authentication required")

    token = creds.credentials
    expected = os.environ.get("DEV_API_TOKEN")
    if not expected or not hmac.compare_digest(token, expected):
        raise HTTPException(status_code=403, detail="Invalid credentials")

    # In real deployment, fetch claims from the IdP session.
    role = os.environ.get("DEV_API_ROLE", "operator")
    namespaces = os.environ.get("DEV_NAMESPACE", "default").split(",")
    return Session(user="dev-user", role=role, scope={"namespaces": namespaces})


def require_role(*allowed_roles: str) -> Callable[[Session], Session]:
    def _dependency(session: Session = Depends(get_session)) -> Session:
        if session.role not in allowed_roles:
            raise HTTPException(status_code=403, detail="Insufficient role")
        return session

    return _dependency


def make_csrf_token(secret: str, user: str) -> str:
    return sha256(f"{secret}:{user}".encode()).hexdigest()


def verify_csrf(request: Request) -> None:
    secret = os.environ.get("SESSION_SECRET")
    if not secret:
        return
    token = request.headers.get("X-CSRF")
    user = request.headers.get("X-User")
    if not token or not user:
        raise HTTPException(status_code=400, detail="Missing CSRF headers")
    expected = make_csrf_token(secret, user)
    if not hmac.compare_digest(token, expected):
        raise HTTPException(status_code=403, detail="CSRF mismatch")
