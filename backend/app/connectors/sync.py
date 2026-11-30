"""
Connector sync — delegates data fetching to the bridge.
Cloud sends a sync command; bridge fetches using its own credentials and indexes locally.
Cloud only manages sync metadata (logs, status, timestamps).
"""
import uuid
from datetime import datetime, timezone

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Connector, ConnectorEndpointGroup, ConnectorSyncLog

log = structlog.get_logger()


async def run_sync(connector_id: str, db: AsyncSession) -> ConnectorSyncLog:
    """Run a full sync for a connector via the bridge tunnel."""
    from app.api.bridge_tunnel import has_tunnel, connector_sync_via_tunnel

    result = await db.execute(select(Connector).where(Connector.id == connector_id))
    connector = result.scalar_one_or_none()
    if not connector:
        raise ValueError(f"Connector {connector_id} not found")

    log_entry = ConnectorSyncLog(
        id=str(uuid.uuid4()),
        connector_id=connector.id,
        tenant_id=connector.tenant_id,
        started_at=datetime.now(timezone.utc),
        status="running",
    )
    db.add(log_entry)
    connector.status = "syncing"
    await db.commit()

    # Load endpoint groups
    result = await db.execute(
        select(ConnectorEndpointGroup).where(
            ConnectorEndpointGroup.connector_id == connector_id,
            ConnectorEndpointGroup.enabled == True,  # noqa: E712
        )
    )
    groups = result.scalars().all()

    endpoint_groups_payload = [
        {
            "sensitivity": g.sensitivity,
            "department": g.department,
            "endpoints": g.endpoints or [],
        }
        for g in groups
    ]

    if not has_tunnel(connector.tenant_id):
        connector.status = "error"
        log_entry.status = "failed"
        log_entry.error = "Bridge not connected — start the AgentTrust Bridge in your network"
        log_entry.finished_at = datetime.now(timezone.utc)
        log_entry.records_synced = 0
        await db.commit()
        log.error("connector_sync_failed", connector_id=connector_id,
                  error="Bridge not connected")
        return log_entry

    sync_result = await connector_sync_via_tunnel(
        tenant_id=connector.tenant_id,
        connector_id=connector.id,
        base_url=connector.base_url,
        endpoint_groups=endpoint_groups_payload,
    )

    if sync_result.get("success"):
        connector.status = "active"
        connector.last_synced_at = datetime.now(timezone.utc)
        log_entry.status = "success"
        total_indexed = sync_result.get("records_indexed", 0)
        log_entry.records_synced = total_indexed
        per_group = total_indexed // max(len(groups), 1)
        for g in groups:
            g.record_count = per_group
    else:
        connector.status = "error"
        log_entry.status = "failed"
        log_entry.error = sync_result.get("error", "Unknown error")
        log.error("connector_sync_failed", connector_id=connector_id,
                  error=log_entry.error)

    log_entry.finished_at = datetime.now(timezone.utc)
    await db.commit()
    return log_entry
