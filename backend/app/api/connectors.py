import json
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import UserContext, get_current_user
from app.connectors.discovery import discover_spec, group_endpoints, validate_connection
from app.connectors.sync import run_sync
from app.db.database import get_db
from app.db.models import Connector, ConnectorEndpointGroup, ConnectorSyncLog

router = APIRouter(prefix="/connectors", tags=["Connectors"])

CONNECTOR_ADMIN_ROLES = {"admin", "it_admin"}


def _require_admin(user: UserContext):
    if not any(r in CONNECTOR_ADMIN_ROLES for r in user.roles):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required.")


# ── Schemas ───────────────────────────────────────────────────────────────────

class DiscoverRequest(BaseModel):
    base_url: str
    auth_type: str  # api_key | bearer | basic | oauth2 | jwt_login | none
    auth_config: dict = {}
    spec_url: str | None = None


class ProbeRequest(BaseModel):
    base_url: str
    auth_type: str = "none"
    auth_config: dict = {}


class EndpointGroupIn(BaseModel):
    name: str
    category: str
    enabled: bool = True
    sensitivity: str = "internal"
    department: str | None = None
    endpoints: list[dict] = []


class ConnectorCreate(BaseModel):
    name: str
    base_url: str
    auth_type: str
    auth_config: dict = {}
    spec_url: str | None = None
    sync_schedule: str = "0 */6 * * *"
    endpoint_groups: list[EndpointGroupIn] = []
    custom_prompt: str | None = None


class ConnectorUpdate(BaseModel):
    name: str | None = None
    base_url: str | None = None
    auth_type: str | None = None
    auth_config: dict | None = None
    spec_url: str | None = None
    sync_schedule: str | None = None
    endpoint_groups: list[EndpointGroupIn] | None = None  # replaces all groups when provided
    custom_prompt: str | None = None


class EndpointGroupUpdate(BaseModel):
    enabled: bool | None = None
    sensitivity: str | None = None
    department: str | None = None
    endpoints: list[dict] | None = None


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("/probe")
async def probe(
    body: ProbeRequest,
    user: UserContext = Depends(get_current_user),
):
    """
    Quick reachability + spec probe — returns whether the URL is reachable,
    HTTP status, and whether a spec was found, without grouping endpoints.
    Use this as the 'Test connection' step before full discovery.
    """
    _require_admin(user)
    import time, httpx as _httpx

    result: dict = {"reachable": False, "status_code": None, "spec_found": False, "spec_url": None, "error": None}
    t0 = time.monotonic()
    try:
        reachable = await validate_connection(body.base_url, body.auth_type, body.auth_config)
        result["reachable"] = reachable
        result["latency_ms"] = int((time.monotonic() - t0) * 1000)
        if reachable:
            spec = await discover_spec(body.base_url, body.auth_type, body.auth_config)
            if spec:
                result["spec_found"] = True
                result["spec_url"] = spec["spec_url"]
                result["endpoint_count"] = len(spec["spec"].get("paths", {}))
    except Exception as exc:
        result["error"] = str(exc)
    return result


@router.post("/discover")
async def discover(
    body: DiscoverRequest,
    user: UserContext = Depends(get_current_user),
):
    """Discover OpenAPI spec and return AI-grouped endpoint suggestions."""
    _require_admin(user)

    reachable = await validate_connection(body.base_url, body.auth_type, body.auth_config)
    if not reachable:
        raise HTTPException(status_code=400, detail="Cannot reach the provided base URL. Check the URL and credentials.")

    result = await discover_spec(body.base_url, body.auth_type, body.auth_config, spec_url=body.spec_url)
    if not result:
        return {
            "spec_found": False,
            "spec_url": None,
            "groups": [],
            "message": "No OpenAPI spec found at common paths. You can add endpoint groups manually.",
        }

    groups = await group_endpoints(result["spec"])
    return {
        "spec_found": True,
        "spec_url": result["spec_url"],
        "groups": groups,
    }


@router.get("")
async def list_connectors(
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _require_admin(user)
    result = await db.execute(
        select(Connector).where(Connector.tenant_id == user.tenant_id)
    )
    connectors = result.scalars().all()
    out = []
    for c in connectors:
        grp_result = await db.execute(
            select(ConnectorEndpointGroup).where(ConnectorEndpointGroup.connector_id == c.id)
        )
        groups = grp_result.scalars().all()
        out.append({
            "id": c.id,
            "name": c.name,
            "base_url": c.base_url,
            "auth_type": c.auth_type,
            "status": c.status,
            "sync_schedule": c.sync_schedule,
            "last_synced_at": c.last_synced_at,
            "created_at": c.created_at,
            "group_count": len(groups),
            "total_records": sum(g.record_count for g in groups),
        })
    return out


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_connector(
    body: ConnectorCreate,
    background_tasks: BackgroundTasks,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _require_admin(user)
    connector = Connector(
        id=str(uuid.uuid4()),
        tenant_id=user.tenant_id,
        name=body.name,
        base_url=body.base_url.rstrip("/"),
        auth_type=body.auth_type,
        auth_config=body.auth_config,
        spec_url=body.spec_url,
        sync_schedule=body.sync_schedule,
        custom_prompt=body.custom_prompt,
        created_by=user.email,
        status="idle",
    )
    db.add(connector)
    await db.flush()

    for grp in body.endpoint_groups:
        db.add(ConnectorEndpointGroup(
            id=str(uuid.uuid4()),
            connector_id=connector.id,
            name=grp.name,
            category=grp.category,
            enabled=grp.enabled,
            sensitivity=grp.sensitivity,
            department=grp.department,
            endpoints=grp.endpoints,
        ))

    await db.commit()

    # Kick off initial sync in background if groups are configured
    if body.endpoint_groups:
        background_tasks.add_task(_bg_sync, connector.id)

    return {"id": connector.id, "name": connector.name, "status": connector.status}


@router.get("/{connector_id}")
async def get_connector(
    connector_id: str,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _require_admin(user)
    result = await db.execute(
        select(Connector).where(Connector.id == connector_id, Connector.tenant_id == user.tenant_id)
    )
    connector = result.scalar_one_or_none()
    if not connector:
        raise HTTPException(status_code=404, detail="Connector not found")

    grp_result = await db.execute(
        select(ConnectorEndpointGroup).where(ConnectorEndpointGroup.connector_id == connector_id)
    )
    groups = grp_result.scalars().all()

    return {
        "id": connector.id,
        "name": connector.name,
        "base_url": connector.base_url,
        "auth_type": connector.auth_type,
        "spec_url": connector.spec_url,
        "status": connector.status,
        "sync_schedule": connector.sync_schedule,
        "last_synced_at": connector.last_synced_at,
        "custom_prompt": connector.custom_prompt or "",
        "created_by": connector.created_by,
        "created_at": connector.created_at,
        "endpoint_groups": [
            {
                "id": g.id,
                "name": g.name,
                "category": g.category,
                "enabled": g.enabled,
                "sensitivity": g.sensitivity,
                "department": g.department,
                "endpoints": g.endpoints,
                "record_count": g.record_count,
            }
            for g in groups
        ],
    }


@router.patch("/{connector_id}")
async def update_connector(
    connector_id: str,
    body: ConnectorUpdate,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _require_admin(user)
    result = await db.execute(
        select(Connector).where(Connector.id == connector_id, Connector.tenant_id == user.tenant_id)
    )
    connector = result.scalar_one_or_none()
    if not connector:
        raise HTTPException(status_code=404, detail="Connector not found")

    if body.name is not None:
        connector.name = body.name
    if body.base_url is not None:
        connector.base_url = body.base_url.rstrip("/")
    if body.auth_type is not None:
        connector.auth_type = body.auth_type
    if body.auth_config is not None:
        connector.auth_config = body.auth_config
    if body.sync_schedule is not None:
        connector.sync_schedule = body.sync_schedule
    if body.spec_url is not None:
        connector.spec_url = body.spec_url
    if body.custom_prompt is not None:
        connector.custom_prompt = body.custom_prompt

    if body.endpoint_groups is not None:
        # Replace all groups
        existing = await db.execute(
            select(ConnectorEndpointGroup).where(ConnectorEndpointGroup.connector_id == connector_id)
        )
        for g in existing.scalars().all():
            await db.delete(g)
        for grp in body.endpoint_groups:
            db.add(ConnectorEndpointGroup(
                id=str(uuid.uuid4()),
                connector_id=connector.id,
                name=grp.name,
                category=grp.category,
                enabled=grp.enabled,
                sensitivity=grp.sensitivity,
                department=grp.department,
                endpoints=grp.endpoints,
            ))

    connector.status = "idle"
    await db.commit()
    return {"id": connector.id, "name": connector.name, "status": connector.status}


@router.patch("/{connector_id}/groups/{group_id}")
async def update_group(
    connector_id: str,
    group_id: str,
    body: EndpointGroupUpdate,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _require_admin(user)
    result = await db.execute(
        select(ConnectorEndpointGroup).where(
            ConnectorEndpointGroup.id == group_id,
            ConnectorEndpointGroup.connector_id == connector_id,
        )
    )
    group = result.scalar_one_or_none()
    if not group:
        raise HTTPException(status_code=404, detail="Group not found")

    if body.enabled is not None:
        group.enabled = body.enabled
    if body.sensitivity is not None:
        group.sensitivity = body.sensitivity
    if body.department is not None:
        group.department = body.department
    if body.endpoints is not None:
        group.endpoints = body.endpoints

    await db.commit()
    return {"id": group.id, "enabled": group.enabled, "sensitivity": group.sensitivity}


@router.post("/{connector_id}/sync")
async def trigger_sync(
    connector_id: str,
    background_tasks: BackgroundTasks,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _require_admin(user)
    result = await db.execute(
        select(Connector).where(Connector.id == connector_id, Connector.tenant_id == user.tenant_id)
    )
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Connector not found")
    background_tasks.add_task(_bg_sync, connector_id)
    return {"message": "Sync started"}


@router.get("/{connector_id}/logs")
async def get_logs(
    connector_id: str,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _require_admin(user)
    result = await db.execute(
        select(ConnectorSyncLog)
        .where(ConnectorSyncLog.connector_id == connector_id)
        .order_by(ConnectorSyncLog.started_at.desc())
        .limit(20)
    )
    logs = result.scalars().all()
    return [
        {
            "id": l.id,
            "started_at": l.started_at,
            "finished_at": l.finished_at,
            "records_synced": l.records_synced,
            "status": l.status,
            "error": l.error,
        }
        for l in logs
    ]


@router.post("/{connector_id}/webhook")
async def receive_webhook(
    connector_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """
    Universal inbound webhook — any external system can POST events here.
    AgentTrust indexes the payload into the RAG store so it's immediately queryable.
    No auth token required; the connector_id in the URL acts as the secret.
    """
    result = await db.execute(
        select(Connector).where(Connector.id == connector_id)
    )
    connector = result.scalar_one_or_none()
    if not connector:
        raise HTTPException(status_code=404, detail="Connector not found")

    try:
        payload = await request.json()
    except Exception:
        payload = {"raw": (await request.body()).decode("utf-8", errors="replace")}

    # Index the webhook payload as a document chunk for immediate RAG availability
    from app.rag.ingestion import ingest_text
    event_type = payload.get("event", payload.get("type", "webhook_event"))
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    title = f"{connector.name} — {event_type}"
    await ingest_text(
        tenant_id=connector.tenant_id,
        source_system=connector.name,
        title=title,
        text=text,
        db=db,
    )

    return {"status": "ok", "indexed": True, "event": event_type}


@router.delete("/{connector_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_connector(
    connector_id: str,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _require_admin(user)
    result = await db.execute(
        select(Connector).where(Connector.id == connector_id, Connector.tenant_id == user.tenant_id)
    )
    connector = result.scalar_one_or_none()
    if not connector:
        raise HTTPException(status_code=404, detail="Connector not found")
    await db.delete(connector)
    await db.commit()


# ── Background sync helper ────────────────────────────────────────────────────

async def _bg_sync(connector_id: str):
    from app.db.database import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        try:
            await run_sync(connector_id, db)
        except Exception as e:
            import structlog
            structlog.get_logger().error("bg_sync_error", connector_id=connector_id, error=str(e))
