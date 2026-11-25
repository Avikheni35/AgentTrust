"""
Generic user identity verification against any external HTTP system.
Admins configure providers via the /v1/identity-providers API.
Results are Redis-cached per (provider, email) for 5 minutes.
"""
import json
from functools import reduce

import httpx
import redis.asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings

_CACHE_TTL = 300  # seconds


def _redis() -> aioredis.Redis:
    return aioredis.from_url(settings.redis_url, decode_responses=True)


def _resolve_field(data: dict, dotted_path: str):
    """Walk a dot-separated path into a nested dict. Returns None if any key is missing."""
    try:
        return reduce(lambda d, k: d[k], dotted_path.split("."), data)
    except (KeyError, TypeError):
        return None


def _build_url(template: str, email: str) -> str:
    return template.replace("{email}", email)


def _build_body(template: dict, email: str) -> dict:
    """Recursively substitute {email} in string values of a dict."""
    result = {}
    for k, v in template.items():
        if isinstance(v, str):
            result[k] = v.replace("{email}", email)
        elif isinstance(v, dict):
            result[k] = _build_body(v, email)
        else:
            result[k] = v
    return result


async def _check_one(provider, email: str) -> tuple[bool, dict | None]:
    """Run one provider check. Returns (found, response_data)."""
    url = _build_url(provider.check_url, email)
    headers = dict(provider.request_headers or {})
    method = (provider.http_method or "GET").upper()
    body = _build_body(provider.request_body or {}, email) if method == "POST" else None

    try:
        async with httpx.AsyncClient(timeout=5) as client:
            if method == "POST":
                resp = await client.post(url, json=body, headers=headers)
            else:
                resp = await client.get(url, headers=headers)

        success_codes = provider.success_http_codes or [200]
        if resp.status_code not in success_codes:
            return False, None

        # HTTP status alone can be sufficient (e.g. 200 = exists, 404 = not found)
        if not provider.active_field:
            return True, resp.json() if resp.content else {}

        # Optional: check a field in the response body
        try:
            data = resp.json()
        except Exception:
            return True, {}

        actual = _resolve_field(data, provider.active_field)
        expected = provider.active_value
        if expected is not None and str(actual).lower() != str(expected).lower():
            return False, data
        return True, data

    except Exception as exc:
        print(f"[user_verification] Provider '{provider.name}' unreachable for {email}: {exc}")
        if provider.fail_open:
            return True, None
        return False, None


async def verify_user(email: str, tenant_id: str, db: AsyncSession) -> tuple[bool, str | None]:
    """
    Check all active identity providers for this tenant.
    Returns (allowed, denial_reason).
    - allowed=True if no providers are configured, or any provider confirms the user.
    - allowed=False only when at least one provider is configured and all deny the user.
    """
    from app.db.models import IdentityProvider

    result = await db.execute(
        select(IdentityProvider).where(
            IdentityProvider.tenant_id == tenant_id,
            IdentityProvider.is_active == True,
        )
    )
    providers = result.scalars().all()

    if not providers:
        return True, None  # no providers configured — open access

    async with _redis() as r:
        for provider in providers:
            cache_key = f"idp:{provider.id}:{email.lower()}"
            cached = await r.get(cache_key)

            if cached is not None:
                entry = json.loads(cached)
                if entry["found"]:
                    return True, None
                continue  # this provider says no; check next

            found, _ = await _check_one(provider, email)
            await r.setex(cache_key, _CACHE_TTL, json.dumps({"found": found}))
            if found:
                return True, None

    return False, f"'{email}' was not found in any configured identity provider."
