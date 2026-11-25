import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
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
    auth_type: str  # api_key | bearer | basic | oauth2
    auth_config: dict = {}
    spec_url: str | None = None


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


class ConnectorUpdate(BaseModel):
    name: str | None = None
    base_url: str | None = None
    auth_type: str | None = None
    auth_config: dict | None = None
    spec_url: str | None = None
    sync_schedule: str | None = None
    endpoint_groups: list[EndpointGroupIn] | None = None  # replaces all groups when provided


class EndpointGroupUpdate(BaseModel):
    enabled: bool | None = None
    sensitivity: str | None = None
    department: str | None = None
    endpoints: list[dict] | None = None


# ── Endpoints ─────────────────────────────────────────────────────────────────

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
