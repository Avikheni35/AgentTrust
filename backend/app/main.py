from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address
from sqlalchemy import select

from app.api import (
    admin, agent_groups, agents, approvals, audit, auth, auth_adapters, auth_providers, bridge, bridge_tunnel,
    checkpoint, connectors, documents, external_agents, identity_providers, mcp_gateway, mcp_tokens, metrics,
    policies, policy_bundle, query, saml, setup, webhooks,
)
from app.auth.jwt_service import hash_password
from app.config import settings
from app.db.database import AsyncSessionLocal, engine, init_db
from app.db.models import Tenant, User

log = structlog.get_logger()


async def _seed_defaults():
    from sqlalchemy import select
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from app.auth.jwt_service import generate_tenant_jwt_secret
    async with AsyncSessionLocal() as db:
        # Default tenant — upsert so concurrent workers don't race
        await db.execute(
            pg_insert(Tenant)
            .values(id="default", name="Default Tenant", slug="default",
                    jwt_secret=generate_tenant_jwt_secret(),
                    tunnel_hmac_secret=generate_tenant_jwt_secret())
            .on_conflict_do_nothing(index_elements=["id"])
        )
        await db.commit()

        # Backfill jwt_secret and tunnel_hmac_secret for existing tenants
        result = await db.execute(
            select(Tenant).where(
                (Tenant.jwt_secret.is_(None)) | (Tenant.tunnel_hmac_secret.is_(None))
            )
        )
        for tenant in result.scalars().all():
            if not tenant.jwt_secret:
                tenant.jwt_secret = generate_tenant_jwt_secret()
            if not tenant.tunnel_hmac_secret:
                tenant.tunnel_hmac_secret = generate_tenant_jwt_secret()
        await db.commit()

        # Default admin user — upsert
        await db.execute(
            pg_insert(User)
            .values(
                tenant_id="default",
                email=settings.default_admin_email,
                password_hash=hash_password(settings.default_admin_password),
                roles=["admin"],
                department="IT",
                region="global",
            )
            .on_conflict_do_nothing(constraint="users_tenant_id_email_key")
        )
        await db.commit()
        log.info("Seed complete", admin=settings.default_admin_email)


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("Starting AgentTrust — initialising database")
    await init_db()
    await _seed_defaults()
    log.info("Database ready")
    yield
    log.info("Shutting down")


# ── Rate limiter (Redis-backed, falls back to memory) ─────────────────────────
limiter = Limiter(key_func=get_remote_address, storage_uri=settings.redis_url)

app = FastAPI(
    title="AgentTrust API",
    description="Universal AI Action Trust Layer for Enterprises",
    version="0.1.0",
    lifespan=lifespan,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:80", "http://localhost:3002"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(admin.router, prefix="/v1")
app.include_router(auth.router, prefix="/v1")
app.include_router(auth_adapters.router, prefix="/v1")
app.include_router(auth_providers.router, prefix="/v1")
app.include_router(query.router, prefix="/v1")
app.include_router(bridge.router, prefix="/v1")
app.include_router(bridge_tunnel.router, prefix="/v1")
app.include_router(mcp_gateway.router, prefix="/v1")
app.include_router(policy_bundle.router, prefix="/v1")
app.include_router(agents.router, prefix="/v1")
app.include_router(agent_groups.router, prefix="/v1")
app.include_router(documents.router, prefix="/v1")
app.include_router(approvals.router, prefix="/v1")
app.include_router(audit.router, prefix="/v1")
app.include_router(connectors.router, prefix="/v1")
app.include_router(policies.router, prefix="/v1")
app.include_router(identity_providers.router, prefix="/v1")
app.include_router(saml.router, prefix="/v1")
app.include_router(mcp_tokens.router, prefix="/v1")
app.include_router(external_agents.router, prefix="/v1")
app.include_router(checkpoint.router, prefix="/v1")
app.include_router(setup.router, prefix="/v1")
app.include_router(metrics.router, prefix="/v1")
app.include_router(webhooks.router, prefix="/v1")


@app.get("/health")
async def health():
    """
    Deep health check — verifies PostgreSQL, Redis, and (optionally) LLM connectivity.
    Returns 200 when all required services are up; 503 with details when any are down.
    """
    import time
    from fastapi import Response

    checks: dict[str, dict] = {}
    overall_ok = True

    # ── PostgreSQL ─────────────────────────────────────────────────────────────
    try:
        t0 = time.monotonic()
        async with engine.connect() as conn:
            await conn.execute(select(1))
        checks["postgres"] = {"status": "ok", "latency_ms": int((time.monotonic() - t0) * 1000)}
    except Exception as exc:  # noqa: BLE001
        checks["postgres"] = {"status": "error", "error": str(exc)}
        overall_ok = False

    # ── Redis ──────────────────────────────────────────────────────────────────
    try:
        import redis.asyncio as aioredis
        t0 = time.monotonic()
        r = aioredis.from_url(settings.redis_url, socket_connect_timeout=2)
        await r.ping()
        await r.aclose()
        checks["redis"] = {"status": "ok", "latency_ms": int((time.monotonic() - t0) * 1000)}
    except Exception as exc:  # noqa: BLE001
        checks["redis"] = {"status": "error", "error": str(exc)}
        overall_ok = False

    # ── LLM reachability (best-effort, non-blocking to overall status) ─────────
    try:
        from app.llm.providers import get_chat_model
        t0 = time.monotonic()
        llm = get_chat_model()
        # invoke with minimal tokens — just validates auth and network
        await llm.ainvoke("ping")
        checks["llm"] = {
            "status": "ok",
            "provider": settings.llm_provider,
            "latency_ms": int((time.monotonic() - t0) * 1000),
        }
    except Exception as exc:  # noqa: BLE001
        # LLM failure is a warning, not a hard outage (cached responses may still work)
        checks["llm"] = {"status": "warn", "provider": settings.llm_provider, "error": str(exc)}

    # ── Bridge tunnels ─────────────────────────────────────────────────────────
    from app.api.bridge_tunnel import _tunnels
    checks["bridge"] = {
        "status": "ok" if _tunnels else "warn",
        "connected_tenants": len(_tunnels),
        "tenant_ids": list(_tunnels.keys()),
    }

    payload = {
        "status": "ok" if overall_ok else "degraded",
        "service": "agenttrust-api",
        "checks": checks,
    }
    status_code = 200 if overall_ok else 503
    from fastapi.responses import JSONResponse
    return JSONResponse(content=payload, status_code=status_code)
