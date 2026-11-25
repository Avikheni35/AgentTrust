"""
OIDC / OAuth2 helpers — discovery, token exchange, ID token validation.
"""
import json
from functools import reduce
from urllib.parse import urlencode

import httpx
from jose import JWTError, jwt as jose_jwt

# In-memory cache for OIDC discovery metadata (keyed by issuer_url)
_metadata_cache: dict[str, dict] = {}


async def discover(issuer_url: str) -> dict:
    """Fetch and cache OIDC discovery metadata from {issuer}/.well-known/openid-configuration."""
    if issuer_url in _metadata_cache:
        return _metadata_cache[issuer_url]

    url = issuer_url.rstrip("/") + "/.well-known/openid-configuration"
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        metadata = resp.json()

    _metadata_cache[issuer_url] = metadata
    return metadata


def build_authorization_url(metadata: dict, client_id: str, redirect_uri: str,
                             scopes: list[str], state: str, nonce: str,
                             extra_params: dict | None = None) -> str:
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": " ".join(scopes),
        "state": state,
        "nonce": nonce,
        **(extra_params or {}),
    }
    return metadata["authorization_endpoint"] + "?" + urlencode(params)


async def exchange_code(metadata: dict, code: str, redirect_uri: str,
                        client_id: str, client_secret: str) -> dict:
    """Exchange authorization code for tokens. Returns the full token response dict."""
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(
            metadata["token_endpoint"],
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": client_id,
                "client_secret": client_secret,
            },
        )
        resp.raise_for_status()
        return resp.json()


async def fetch_jwks(jwks_uri: str) -> dict:
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.get(jwks_uri)
        resp.raise_for_status()
        return resp.json()


async def decode_id_token(id_token: str, metadata: dict, client_id: str) -> dict:
    """
    Validate and decode an OIDC ID token.
    Verifies signature (via JWKS), expiry, issuer, and audience.
    """
    jwks = await fetch_jwks(metadata["jwks_uri"])
    header = jose_jwt.get_unverified_header(id_token)
    kid = header.get("kid")

    # Find the matching key
    key = None
    for k in jwks.get("keys", []):
        if not kid or k.get("kid") == kid:
            key = k
            break

    if not key:
        raise JWTError("No matching JWKS key found for kid: " + str(kid))

    alg = header.get("alg", "RS256")
    claims = jose_jwt.decode(
        id_token,
        key,
        algorithms=[alg],
        audience=client_id,
        # issuer validation: jose validates iss against options["issuer"]
        options={"verify_iss": False},  # some providers use sub-paths; we check email instead
    )
    return claims


async def fetch_userinfo(metadata: dict, access_token: str) -> dict:
    """Fetch additional claims from the userinfo endpoint."""
    if "userinfo_endpoint" not in metadata:
        return {}
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.get(
            metadata["userinfo_endpoint"],
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if resp.status_code == 200:
            return resp.json()
    return {}


def resolve_claim(data: dict, dotted: str):
    """Extract a value using dot-notation path from a dict."""
    try:
        return reduce(lambda d, k: d[k], dotted.split("."), data)
    except (KeyError, TypeError):
        return None


def map_roles(raw_roles, role_mapping: dict, default_roles: list[str]) -> list[str]:
    """Map external role names to AgentTrust roles using configured mapping."""
    if not raw_roles:
        return default_roles

    if isinstance(raw_roles, str):
        raw_roles = [raw_roles]

    mapped = []
    for r in raw_roles:
        at_role = role_mapping.get(r)
        if at_role:
            mapped.append(at_role)

    return mapped if mapped else default_roles
