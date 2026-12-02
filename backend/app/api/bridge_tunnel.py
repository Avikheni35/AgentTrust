"""
WebSocket tunnel server — bridge containers connect here on startup.
Cloud routes external agent/MCP tool calls down to the bridge via this tunnel.
Bridge initiates the connection (outbound only — no inbound firewall rules needed).
"""
import asyncio
import hashlib
import hmac
import json
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect

from app.auth.dependencies import UserContext, get_current_user, get_current_user_ws, require_role

router = APIRouter(prefix="/bridge-tunnel", tags=["Bridge Tunnel"])

# Active tunnel connections: tenant_id → WebSocket
_tunnels: dict[str, WebSocket] = {}

# Pending call futures: call_id → Future
_pending: dict[str, asyncio.Future] = {}

# HMAC secrets per tenant (loaded when bridge connects)
_hmac_secrets: dict[str, str] = {}


def _sign_message(payload: dict, secret: str) -> str:
    """HMAC-SHA256 signature over the JSON payload."""
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()


def _add_signature(payload: dict, tenant_id: str) -> dict:
    """Add timestamp + HMAC signature to outgoing message if secret available."""
    secret = _hmac_secrets.get(tenant_id)
    if not secret:
        return payload
    payload = dict(payload)
    payload["_ts"] = int(time.time())
    payload["_sig"] = _sign_message({k: v for k, v in payload.items() if k != "_sig"}, secret)
    return payload


def get_tunnel(tenant_id: str) -> WebSocket | None:
    return _tunnels.get(tenant_id)


def has_tunnel(tenant_id: str) -> bool:
    return tenant_id in _tunnels


async def query_via_tunnel(
    tenant_id: str,
    question: str,
    user_token: str,
    approved_tool: str | None = None,
    timeout: int = 60,
) -> dict | None:
    """
    Delegate a full query to the bridge.
    user_token is the caller's raw Keycloak JWT — the bridge verifies it
    independently so it never trusts externally-provided role strings.
    Returns the bridge answer dict, or None if the bridge is not connected.
    """
    ws = _tunnels.get(tenant_id)
    if not ws:
        return None

    call_id = str(uuid.uuid4())
    future: asyncio.Future = asyncio.get_running_loop().create_future()
    _pending[call_id] = future

    try:
        msg = _add_signature({
            "id": call_id,
            "type": "query",
            "question": question,
            "user_token": user_token,
            "tenant_id": tenant_id,
            "approved_tool": approved_tool,
        }, tenant_id)
        await ws.send_text(json.dumps(msg))
        return await asyncio.wait_for(future, timeout=timeout)
    except asyncio.TimeoutError:
        return None
    except Exception:
        return None
    finally:
        _pending.pop(call_id, None)


async def rag_query_via_tunnel(
    tenant_id: str,
    question: str,
    user_context: dict,
    top_k: int = 8,
    source_systems: list[str] | None = None,
    departments: list[str] | None = None,
    timeout: int = 30,
) -> list[dict]:
    """Ask the bridge to search its local RAG store. Returns chunk dicts."""
    ws = _tunnels.get(tenant_id)
    if not ws:
        return []

    call_id = str(uuid.uuid4())
    future: asyncio.Future = asyncio.get_running_loop().create_future()
    _pending[call_id] = future

    try:
        msg = _add_signature({
            "id": call_id,
            "type": "rag_query",
            "question": question,
            "tenant_id": tenant_id,
            "user_context": user_context,
            "top_k": top_k,
            "source_systems": source_systems,
            "departments": departments,
        }, tenant_id)
        await ws.send_text(json.dumps(msg))
        result = await asyncio.wait_for(future, timeout=timeout)
        return result.get("chunks", [])
    except asyncio.TimeoutError:
        return []
    except Exception:
        return []
    finally:
        _pending.pop(call_id, None)


async def rag_ingest_via_tunnel(
    tenant_id: str,
    chunks: list[dict],
    timeout: int = 60,
) -> dict:
    """Send document chunks to the bridge for local embedding + storage."""
    ws = _tunnels.get(tenant_id)
    if not ws:
        return {"success": False, "error": "Bridge not connected", "chunks_created": 0}

    call_id = str(uuid.uuid4())
    future: asyncio.Future = asyncio.get_running_loop().create_future()
    _pending[call_id] = future

    try:
        msg = _add_signature({
            "id": call_id,
            "type": "rag_ingest",
            "tenant_id": tenant_id,
            "chunks": chunks,
        }, tenant_id)
        await ws.send_text(json.dumps(msg))
        result = await asyncio.wait_for(future, timeout=timeout)
        return result
    except asyncio.TimeoutError:
        return {"success": False, "error": "Bridge did not respond in time", "chunks_created": 0}
    except Exception as e:
        return {"success": False, "error": str(e), "chunks_created": 0}
    finally:
        _pending.pop(call_id, None)


async def connector_sync_via_tunnel(
    tenant_id: str,
    connector_id: str,
    base_url: str,
    endpoint_groups: list[dict],
    timeout: int = 300,
) -> dict:
    """Ask bridge to sync a connector using its own local credentials."""
    ws = _tunnels.get(tenant_id)
    if not ws:
        return {"success": False, "error": "Bridge not connected", "records_indexed": 0}

    call_id = str(uuid.uuid4())
    future: asyncio.Future = asyncio.get_running_loop().create_future()
    _pending[call_id] = future

    try:
        msg = _add_signature({
            "id": call_id,
            "type": "connector_sync",
            "tenant_id": tenant_id,
            "connector_id": connector_id,
            "base_url": base_url,
            "endpoint_groups": endpoint_groups,
        }, tenant_id)
        await ws.send_text(json.dumps(msg))
        result = await asyncio.wait_for(future, timeout=timeout)
        return result
    except asyncio.TimeoutError:
        return {"success": False, "error": "Bridge sync timed out", "records_indexed": 0}
    except Exception as e:
        return {"success": False, "error": str(e), "records_indexed": 0}
    finally:
        _pending.pop(call_id, None)


async def push_policy_bundle(tenant_id: str, bundle: dict) -> None:
    """Fire-and-forget: push an updated policy bundle to the bridge via its tunnel."""
    ws = _tunnels.get(tenant_id)
    if not ws:
        return
    try:
        msg = _add_signature({"id": str(uuid.uuid4()), "type": "policy_sync", "bundle": bundle}, tenant_id)
        await ws.send_text(json.dumps(msg))
    except Exception:
        pass  # non-fatal — bridge will pick it up on next restart


async def call_via_tunnel(tenant_id: str, tool: str, params: dict, timeout: int = 30, user_context: dict | None = None) -> dict:
    """Send a tool call to the bridge via its tunnel. Returns the result.
    If the calling user logged in via credential delegation, their external token is injected
    into user_context so the bridge calls the downstream API as that user, not the service account."""
    ws = _tunnels.get(tenant_id)
    if not ws:
        return {"success": False, "error": "Bridge tunnel not connected for this tenant"}

    # Attach external token so bridge authenticates to downstream API as this user
    ctx = dict(user_context or {})
    email = ctx.get("email")
    if email:
        from app.api.auth import get_external_token
        ext_token = await get_external_token(tenant_id, email)
        if ext_token:
            ctx["external_token"] = ext_token

    call_id = str(uuid.uuid4())
    future: asyncio.Future = asyncio.get_running_loop().create_future()
    _pending[call_id] = future

    try:
        msg = _add_signature({"id": call_id, "tool": tool, "params": params, "user_context": ctx}, tenant_id)
        await ws.send_text(json.dumps(msg))
        result = await asyncio.wait_for(future, timeout=timeout)
        return result
    except asyncio.TimeoutError:
        return {"success": False, "error": "Bridge did not respond in time"}
    except Exception as e:
        return {"success": False, "error": str(e)}
    finally:
        _pending.pop(call_id, None)


@router.websocket("")
async def tunnel_ws(ws: WebSocket, token: str = ""):
    """
    Bridge connects here with its AT_TOKEN.
    Stays connected — receives tool call requests, sends results back.
    """
    await ws.accept()

    # Authenticate the bridge
    try:
        from app.auth.dependencies import _validate_token
        from app.db.database import AsyncSessionLocal
        from sqlalchemy import select
        from app.db.models import Tenant as TenantModel
        async with AsyncSessionLocal() as db:
            user = await _validate_token(token, db)
            tenant_id = user.tenant_id
            result = await db.execute(select(TenantModel.tunnel_hmac_secret).where(TenantModel.id == tenant_id))
            hmac_secret = result.scalar_one_or_none()
    except Exception:
        await ws.close(code=4001, reason="Unauthorized")
        return

    _tunnels[tenant_id] = ws
    if hmac_secret:
        _hmac_secrets[tenant_id] = hmac_secret
        # Send HMAC secret to bridge so it can verify future messages
        await ws.send_text(json.dumps({"type": "hello", "tunnel_hmac_secret": hmac_secret}))
    print(f"[tunnel] Bridge connected for tenant {tenant_id}")

    try:
        async for raw in ws.iter_text():
            try:
                msg = json.loads(raw)
                call_id = msg.get("id")
                if call_id and call_id in _pending:
                    result = msg.get("result") or {"error": msg.get("error")}
                    if not _pending[call_id].done():
                        _pending[call_id].set_result(result)
            except Exception as e:
                print(f"[tunnel] Message error: {e}")
    except WebSocketDisconnect:
        pass
    finally:
        _tunnels.pop(tenant_id, None)
        _hmac_secrets.pop(tenant_id, None)
        print(f"[tunnel] Bridge disconnected for tenant {tenant_id}")


@router.post("/reconnect")
async def force_reconnect(user: UserContext = Depends(require_role("admin"))):
    """Close the active bridge tunnel for this tenant.
    The bridge auto-reconnects immediately — use this to force a fresh policy sync."""
    ws = _tunnels.get(user.tenant_id)
    if ws is None:
        raise HTTPException(status_code=404, detail="No active bridge tunnel for this tenant")
    try:
        await ws.close(code=1001, reason="Admin-requested reconnect")
    except Exception:
        pass
    _tunnels.pop(user.tenant_id, None)
    _hmac_secrets.pop(user.tenant_id, None)
    return {"status": "disconnected", "message": "Bridge will reconnect automatically"}
