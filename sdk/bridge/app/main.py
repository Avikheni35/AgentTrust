import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from .config import settings
from .discovery import fetch_spec, spec_to_tools
from .executor import execute_tool
from . import integrations, tool_selector, local_rag, policy_cache, audit_sender, tunnel


# ── Startup ───────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    integrations.load_initial()
    policy_cache.load()

    audit_sender.configure(settings.at_url, settings.at_token)

    # Seed from legacy single-API env vars
    if settings.api_url and not integrations.get_all():
        await _add_integration_from_env()

    # Seed from INTEGRATIONS JSON env var
    if settings.integrations_json:
        await _add_integrations_from_json()

    # Sync policy bundle from cloud
    if settings.at_token and settings.at_url:
        asyncio.create_task(_sync_policy_and_register())

    # Establish tunnel to cloud (for external MCP agents)
    tunnel.configure(settings.at_url, settings.at_token, _execute_tool_by_name)
    asyncio.create_task(tunnel.run())

    # Background audit flush
    asyncio.create_task(audit_sender.background_flush_loop())

    # Warm up embedding model
    asyncio.create_task(_warm_up_tools())

    yield


app = FastAPI(title="AgentTrust Bridge", lifespan=lifespan)


# ── Init helpers ──────────────────────────────────────────────────────────────

async def _add_integration_from_env():
    from .integrations import AuthConfig, add
    auth = AuthConfig(
        type=settings.api_auth_type,
        api_key=settings.api_key,
        api_key_header=settings.api_key_header,
        bearer_token=settings.api_bearer_token,
        username=settings.api_username,
        password=settings.api_password,
    )
    intg = add(name="Default API", url=settings.api_url, auth=auth)
    await _discover_integration(intg.id)


async def _add_integrations_from_json():
    from .integrations import AuthConfig, add, get_all
    try:
        items = json.loads(settings.integrations_json)
        existing_urls = {i.url for i in get_all()}
        for item in items:
            if item.get("url") in existing_urls:
                continue
            auth = AuthConfig(
                type=item.get("auth_type", "api_key"),
                api_key=item.get("api_key", ""),
                api_key_header=item.get("api_key_header", "X-API-Key"),
                bearer_token=item.get("bearer_token", ""),
                username=item.get("username", ""),
                password=item.get("password", ""),
            )
            intg = add(name=item.get("name", item["url"]), url=item["url"], auth=auth)
            await _discover_integration(intg.id)
    except Exception as e:
        print(f"[bridge] Failed to parse INTEGRATIONS: {e}")


async def _discover_integration(integration_id: str):
    from .integrations import get, update_tools
    from datetime import datetime, timezone
    intg = get(integration_id)
    if not intg:
        return
    spec = await fetch_spec(intg.url)
    if not spec:
        print(f"[bridge] No OpenAPI spec found for {intg.url}")
        return
    tools = spec_to_tools(spec, prefix=intg.id)
    update_tools(integration_id, tools, datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
    print(f"[bridge] ✓ {intg.name}: {len(tools)} tools discovered")
    tool_selector.invalidate_all()


async def _sync_policy_and_register():
    synced = await policy_cache.sync_from_cloud(settings.at_url, settings.at_token)
    if synced:
        print("[bridge] ✓ Policy bundle synced from cloud")
    await _register_with_agenttrust()


async def _register_with_agenttrust():
    enabled = integrations.all_enabled_tools()
    tools_payload = [t.to_dict() for _, t in enabled]
    payload = {
        "api_url": settings.api_url or (integrations.get_all()[0].url if integrations.get_all() else ""),
        "api_title": "Multi-integration Bridge",
        "bridge_url": settings.bridge_callback_url,
        "tools": tools_payload,
    }
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                f"{settings.at_url}/v1/bridges/register",
                json=payload,
                headers={"Authorization": f"Bearer {settings.at_token}"},
            )
            if resp.status_code in (200, 201):
                print(f"[bridge] ✓ Registered {len(tools_payload)} tools with AgentTrust")
    except Exception as e:
        print(f"[bridge] Registration failed: {e}")


async def _warm_up_tools():
    enabled = integrations.all_enabled_tools()
    if enabled:
        tool_dicts = [t.to_dict() for _, t in enabled]
        tool_selector.warm_up(tool_dicts)
        print(f"[bridge] ✓ Tool embeddings warmed up ({len(tool_dicts)} tools)")


async def _execute_tool_by_name(tool_name: str, params: dict) -> dict:
    """Used by the tunnel to execute calls from external agents."""
    for iid, t in integrations.all_enabled_tools():
        if t.name == tool_name:
            return await execute_tool(t, params)
    return {"success": False, "error": f"Tool '{tool_name}' not found or disabled"}


# ── UI ────────────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def ui():
    ui_path = Path(__file__).parent / "ui" / "index.html"
    return HTMLResponse(ui_path.read_text())


# ── Status ────────────────────────────────────────────────────────────────────

@app.get("/status")
async def status():
    all_intg = integrations.get_all()
    enabled_tools = integrations.all_enabled_tools()
    return {
        "integrations": len(all_intg),
        "total_tools": sum(len(i.tools) for i in all_intg),
        "enabled_tools": len(enabled_tools),
        "tunnel_connected": tunnel.is_connected(),
        "policy_bundle_version": policy_cache.bundle_version(),
        "policy_loaded": policy_cache.is_loaded(),
        "rag_docs": local_rag.count(),
        "agenttrust_url": settings.at_url,
        "llm_backend": settings.llm_backend,
    }


# ── Integrations ──────────────────────────────────────────────────────────────

class AddIntegrationRequest(BaseModel):
    name: str
    url: str
    auth_type: str = "api_key"
    api_key: str = ""
    api_key_header: str = "X-API-Key"
    bearer_token: str = ""
    username: str = ""
    password: str = ""
    spec_url: str = ""


@app.get("/integrations")
async def list_integrations():
    return {"integrations": [i.to_dict() for i in integrations.get_all()]}


@app.post("/integrations")
async def add_integration(body: AddIntegrationRequest):
    from .integrations import AuthConfig, add
    auth = AuthConfig(
        type=body.auth_type,
        api_key=body.api_key,
        api_key_header=body.api_key_header,
        bearer_token=body.bearer_token,
        username=body.username,
        password=body.password,
    )
    intg = add(name=body.name, url=body.url, auth=auth, spec_url=body.spec_url)
    asyncio.create_task(_discover_integration(intg.id))
    return intg.to_dict()


@app.delete("/integrations/{integration_id}")
async def remove_integration(integration_id: str):
    integrations.remove(integration_id)
    tool_selector.invalidate_all()
    return {"removed": integration_id}


@app.post("/integrations/{integration_id}/sync")
async def sync_integration(integration_id: str):
    asyncio.create_task(_discover_integration(integration_id))
    asyncio.create_task(_register_with_agenttrust())
    return {"message": "Sync started"}


# ── Tools ─────────────────────────────────────────────────────────────────────

@app.get("/tools")
async def list_all_tools():
    result: dict[str, list] = {}
    for intg in integrations.get_all():
        result[intg.name] = [t.to_dict() for t in intg.tools]
    return {"tools": result, "total": sum(len(v) for v in result.values())}


@app.post("/integrations/{integration_id}/tools/{tool_name}/toggle")
async def toggle_tool(integration_id: str, tool_name: str):
    tool = integrations.toggle_tool(integration_id, tool_name)
    if not tool:
        raise HTTPException(404, f"Tool '{tool_name}' not found")
    tool_selector.invalidate(tool_name)
    asyncio.create_task(_register_with_agenttrust())
    return tool.to_dict()


class SensitivityUpdate(BaseModel):
    sensitivity: str


@app.post("/integrations/{integration_id}/tools/{tool_name}/sensitivity")
async def set_sensitivity(integration_id: str, tool_name: str, body: SensitivityUpdate):
    allowed = {"public", "internal", "confidential", "restricted"}
    if body.sensitivity not in allowed:
        raise HTTPException(400, f"Must be one of: {allowed}")
    tool = integrations.set_tool_sensitivity(integration_id, tool_name, body.sensitivity)
    if not tool:
        raise HTTPException(404, "Tool not found")
    return tool.to_dict()


# ── Query (main endpoint — SDK points here) ───────────────────────────────────

class QueryRequest(BaseModel):
    question: str
    user_id: str = "anonymous"
    user_role: str = "guest"
    tenant_id: str = "default"
    approved_tool: str | None = None
    max_sources: int = 5


@app.post("/query")
async def query(body: QueryRequest):
    from . import query_handler
    result = await query_handler.handle(
        question=body.question,
        user_id=body.user_id,
        user_role=body.user_role,
        tenant_id=body.tenant_id,
        approved_tool=body.approved_tool,
    )
    return result


# ── MCP endpoint (for Claude Desktop, Cursor, etc.) ──────────────────────────

@app.post("/mcp")
async def mcp_jsonrpc(body: dict):
    """
    MCP protocol over HTTP POST (JSON-RPC 2.0).
    Claude Desktop, Cursor, and any MCP-compatible agent can connect here.
    """
    method = body.get("method")
    req_id = body.get("id")

    if method == "initialize":
        return {
            "jsonrpc": "2.0", "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "agenttrust-bridge", "version": "1.0.0"},
            },
        }

    if method == "tools/list":
        enabled = integrations.all_enabled_tools()
        tools = []
        for _, t in enabled:
            props = {}
            required = []
            for p in t.params:
                props[p.name] = {"type": p.type or "string",
                                 "description": p.description or p.name}
                if p.required:
                    required.append(p.name)
            tools.append({
                "name": t.name,
                "description": t.description or "",
                "inputSchema": {
                    "type": "object",
                    "properties": props,
                    "required": required,
                },
            })
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": tools}}

    if method == "tools/call":
        params = body.get("params", {})
        tool_name = params.get("name")
        arguments = params.get("arguments", {})

        result = await _execute_tool_by_name(tool_name, arguments)
        content = json.dumps(result.get("data") or {"error": result.get("error")}, default=str)

        return {
            "jsonrpc": "2.0", "id": req_id,
            "result": {
                "content": [{"type": "text", "text": content}],
                "isError": not result.get("success", True),
            },
        }

    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": "Method not found"}}


# ── Execute (called by AgentTrust cloud via tunnel fallback) ──────────────────

class ExecuteRequest(BaseModel):
    tool: str
    params: dict[str, Any] = {}


@app.post("/execute")
async def execute(body: ExecuteRequest):
    result = await _execute_tool_by_name(body.tool, body.params)
    return result
