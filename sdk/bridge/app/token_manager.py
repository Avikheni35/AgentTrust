"""
Manages the AgentTrust JWT for the bridge.
If AT_TOKEN is set, uses it directly.
Otherwise logs in via AgentTrust's own /v1/auth/login endpoint.
"""
import time

import httpx

from .config import settings

_token: str = ""
_expires_at: float = 0.0


async def get_token() -> str:
    global _token, _expires_at

    if settings.at_token and settings.at_token != "test":
        return settings.at_token

    if _token and time.time() < _expires_at - 60:
        return _token

    if not settings.at_username or not settings.at_password:
        print("[token] No AT_USERNAME/AT_PASSWORD set — cannot fetch token")
        return _token

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                f"{settings.at_url}/v1/auth/login",
                json={"email": settings.at_username, "password": settings.at_password},
            )
            resp.raise_for_status()
            data = resp.json()
            _token = data["access_token"]
            # AgentTrust tokens expire in jwt_access_token_expire_hours (default 8h)
            _expires_at = time.time() + 8 * 3600
            print(f"[token] ✓ Logged in as {settings.at_username}")
            return _token
    except Exception as e:
        print(f"[token] Login failed: {e}")
        return _token
