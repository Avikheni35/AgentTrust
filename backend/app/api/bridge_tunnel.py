"""
WebSocket tunnel server — bridge containers connect here on startup.
Cloud routes external agent/MCP tool calls down to the bridge via this tunnel.
Bridge initiates the connection (outbound only — no inbound firewall rules needed).
"""
import asyncio
import json
import uuid

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect

from app.auth.dependencies import UserContext, get_current_user_ws

router = APIRouter(prefix="/bridge-tunnel", tags=["Bridge Tunnel"])

# Active tunnel connections: tenant_id → WebSocket
_tunnels: dict[str, WebSocket] = {}

# Pending call futures: call_id → Future
_pending: dict[str, asyncio.Future] = {}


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
    loop = asyncio.get_event_loop()
    future: asyncio.Future = loop.create_future()
    _pending[call_id] = future

    try:
        await ws.send_text(json.dumps({
            "id": call_id,
            "type": "query",
            "question": question,
            "user_token": user_token,   # signed JWT — bridge verifies this
            "tenant_id": tenant_id,
            "approved_tool": approved_tool,
        }))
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
    loop = asyncio.get_event_loop()
    future: asyncio.Future = loop.create_future()
    _pending[call_id] = future

    try:
        await ws.send_text(json.dumps({
            "id": call_id,
            "type": "rag_query",
            "question": question,
            "tenant_id": tenant_id,
            "user_context": user_context,
            "top_k": top_k,
            "source_systems": source_systems,
            "departments": departments,
        }))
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
    loop = asyncio.get_event_loop()
    future: asyncio.Future = loop.create_future()
    _pending[call_id] = future

    try:
        await ws.send_text(json.dumps({
            "id": call_id,
            "type": "rag_ingest",
            "tenant_id": tenant_id,
            "chunks": chunks,
        }))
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
    loop = asyncio.get_event_loop()
    future: asyncio.Future = loop.create_future()
    _pending[call_id] = future

    try:
        await ws.send_text(json.dumps({
            "id": call_id,
            "type": "connector_sync",
            "tenant_id": tenant_id,
            "connector_id": connector_id,
            "base_url": base_url,
            "endpoint_groups": endpoint_groups,
        }))
        result = await asyncio.wait_for(future, timeout=timeout)
        return result
    except asyncio.TimeoutError:
        return {"success": False, "error": "Bridge sync timed out", "records_indexed": 0}
    except Exception as e:
        return {"success": False, "error": str(e), "records_indexed": 0}
    finally:
        _pending.pop(call_id, None)


async def call_via_tunnel(tenant_id: str, tool: str, params: dict, timeout: int = 30) -> dict:
    """Send a tool call to the bridge via its tunnel. Returns the result."""
    ws = _tunnels.get(tenant_id)
    if not ws:
        return {"success": False, "error": "Bridge tunnel not connected for this tenant"}

    call_id = str(uuid.uuid4())
    loop = asyncio.get_event_loop()
    future: asyncio.Future = loop.create_future()
    _pending[call_id] = future

    try:
        await ws.send_text(json.dumps({"id": call_id, "tool": tool, "params": params}))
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
        async with AsyncSessionLocal() as db:
            user = await _validate_token(token, db)
        tenant_id = user.tenant_id
    except Exception:
        await ws.close(code=4001, reason="Unauthorized")
        return

    _tunnels[tenant_id] = ws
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
        print(f"[tunnel] Bridge disconnected for tenant {tenant_id}")
