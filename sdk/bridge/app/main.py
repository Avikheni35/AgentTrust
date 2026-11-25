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
from .token_manager import get_token
from .mcp_server import router as mcp_router


# ── Startup ───────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    integrations.load_initial()
    policy_cache.load()

    # Fetch a fresh cloud token (handles Keycloak auto-login)
    token = await get_token()
    audit_sender.configure(settings.at_url, token)

    # Pull connectors from AgentTrust cloud (preferred — zero-config SaaS flow)
    if token and settings.at_url:
        pulled = await _pull_connectors_from_cloud()
        if pulled:
            print(f"[bridge] ✓ Pulled {pulled} connector(s) from AgentTrust")

    # Seed from legacy single-API env vars (fallback when cloud pull finds nothing)
    if settings.api_url and not integrations.get_all():
        await _add_integration_from_env()

    # Seed from INTEGRATIONS JSON env var
    if settings.integrations_json:
        await _add_integrations_from_json()

    # Sync policy bundle from cloud
    if token and settings.at_url:
        asyncio.create_task(_sync_policy_and_register())

    # Establish tunnel to cloud (for external MCP agents)
    # on_connect re-registers tools so the backend always knows about them after a restart
    tunnel.configure(settings.at_url, token, _execute_tool_by_name, on_connect=_register_with_agenttrust)
    asyncio.create_task(tunnel.run())

    # Background audit flush
    asyncio.create_task(audit_sender.background_flush_loop())

    # Warm up embedding model
    asyncio.create_task(_warm_up_tools())

    yield


app = FastAPI(title="AgentTrust Bridge", lifespan=lifespan)
app.include_router(mcp_router)


# ── Init helpers ──────────────────────────────────────────────────────────────

async def _pull_connectors_from_cloud() -> int:
    """Fetch connector configs from AgentTrust and register them as integrations."""
    from .integrations import AuthConfig, add, get_all
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(
                f"{settings.at_url}/v1/bridge/connectors",
                headers={"Authorization": f"Bearer {await get_token()}"},
            )
            if resp.status_code != 200:
                print(f"[bridge] Could not pull connectors: HTTP {resp.status_code}")
                return 0
            data = resp.json()
    except Exception as e:
        print(f"[bridge] Cloud connector pull failed: {e}")
        return 0

    existing_ids = {i.id for i in get_all()}
    count = 0
    for c in data.get("connectors", []):
        if c["id"] in existing_ids:
            # Refresh auth and sensitivity from cloud in case they changed
            ac = c.get("auth_config") or {}
            from .integrations import get as _get_intg
            intg_existing = _get_intg(c["id"])
            if intg_existing:
                intg_existing.auth.type = c.get("auth_type", intg_existing.auth.type)
                intg_existing.auth.username = ac.get("username", intg_existing.auth.username)
                intg_existing.auth.password = ac.get("password", intg_existing.auth.password)
                intg_existing.auth.username_field = ac.get("username_field", "email")
                intg_existing.auth.login_path = ac.get("login_path", intg_existing.auth.login_path)
                intg_existing.auth.token_field = ac.get("token_field", intg_existing.auth.token_field)
                intg_existing.auth.bearer_token = ac.get("token", intg_existing.auth.bearer_token)
                intg_existing.auth.api_key = ac.get("key", intg_existing.auth.api_key)
                intg_existing.auth.api_key_header = ac.get("header", intg_existing.auth.api_key_header)
            if c.get("sensitivity_map"):
                _apply_sensitivity_map(c["id"], c["sensitivity_map"])
            continue
        # Build auth from connector config stored in AgentTrust
        ac = c.get("auth_config") or {}
        auth = AuthConfig(
            type=c.get("auth_type", settings.api_auth_type),
            api_key=ac.get("key", settings.api_key),
            api_key_header=ac.get("header", settings.api_key_header),
            bearer_token=ac.get("token", settings.api_bearer_token),
            username=ac.get("username", settings.api_username),
            password=ac.get("password", settings.api_password),
            username_field=ac.get("username_field", "email"),
            login_path=ac.get("login_path", settings.api_login_path),
            token_field=ac.get("token_field", settings.api_token_field),
            login_extra=ac.get("login_extra", {"tenantCode": settings.api_login_tenant_code} if settings.api_login_tenant_code else {}),
        )
        intg = add(
            name=c["name"],
            url=c["base_url"],
            auth=auth,
            spec_url=c.get("spec_url") or "",
            integration_id=c["id"],
        )
        await _discover_integration(intg.id)
        if c.get("sensitivity_map"):
            _apply_sensitivity_map(intg.id, c["sensitivity_map"])
        count += 1
    return count


def _apply_sensitivity_map(integration_id: str, sensitivity_map: dict):
    """Apply path→sensitivity mappings from connector endpoint groups to tools."""
    from .integrations import get, set_tool_sensitivity
    intg = get(integration_id)
    if not intg:
        return
    for tool in intg.tools:
        sensitivity = sensitivity_map.get(tool.path)
        if sensitivity:
            set_tool_sensitivity(integration_id, tool.name, sensitivity)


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
    intg = add(name="Default API", url=settings.api_url, auth=auth,
               spec_url=settings.api_spec_url)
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
    # Load spec from bundled file, explicit URL, or by probing the API
    spec = None
    if intg.spec_url:
        if intg.spec_url.startswith("bundled:"):
            # Load from /bridge/app/specs/<name>.json
            import json
            spec_name = intg.spec_url.removeprefix("bundled:")
            spec_file = Path(__file__).parent / "specs" / spec_name
            if spec_file.exists():
                spec = json.loads(spec_file.read_text())
                print(f"[bridge] Loaded bundled spec: {spec_name}")
        else:
            spec = await fetch_spec(intg.spec_url)
    if not spec:
        spec = await fetch_spec(intg.url)
    if not spec:
        print(f"[bridge] No OpenAPI spec found for {intg.name}")
        return
    tools = spec_to_tools(spec, prefix=intg.id)
    update_tools(integration_id, tools, datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
    print(f"[bridge] ✓ {intg.name}: {len(tools)} tools discovered")
    tool_selector.invalidate_all()


async def _sync_policy_and_register():
    synced = await policy_cache.sync_from_cloud(settings.at_url, await get_token())
    if synced:
        print("[bridge] ✓ Policy bundle synced from cloud")
    await _register_with_agenttrust()


_registered_with_at: bool = False


async def _register_with_agenttrust():
    global _registered_with_at
    enabled = integrations.all_enabled_tools()
    tools_payload = [t.to_dict() for _, t in enabled]
    if not tools_payload:
        return  # nothing to register — don't overwrite a previous valid registration

    # Collect custom prompts from all integrations that have them
    all_intg = integrations.get_all()
    custom_prompts = [i.custom_prompt for i in all_intg if i.custom_prompt.strip()]

    payload = {
        "api_url": settings.api_url or (all_intg[0].url if all_intg else ""),
        "api_title": "Multi-integration Bridge",
        "bridge_url": settings.bridge_callback_url,
        "tools": tools_payload,
        "custom_prompt": "\n\n".join(custom_prompts),
    }
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                f"{settings.at_url}/v1/bridge/register",
                json=payload,
                headers={"Authorization": f"Bearer {await get_token()}"},
            )
            if resp.status_code in (200, 201):
                _registered_with_at = True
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


@app.get("/specs/{spec_name}")
async def serve_spec(spec_name: str):
    """Serve bundled OpenAPI specs — bridge fetches these on startup for known integrations."""
    import json
    spec_path = Path(__file__).parent / "specs" / spec_name
    if not spec_path.exists() or spec_path.suffix != ".json":
        raise HTTPException(404, "Spec not found")
    return json.loads(spec_path.read_text())


# ── Status ────────────────────────────────────────────────────────────────────

@app.get("/status")
async def status():
    all_intg = integrations.get_all()
    enabled_tools = integrations.all_enabled_tools()
    # Aggregate URLs for display
    api_urls = list({i.url for i in all_intg}) if all_intg else []
    last_sync = max(
        (i.last_sync for i in all_intg if i.last_sync), default=None
    )
    return {
        "integrations": len(all_intg),
        "total_tools": sum(len(i.tools) for i in all_intg),
        "enabled_tools": len(enabled_tools),
        "api_url": api_urls[0] if len(api_urls) == 1 else (", ".join(api_urls) if api_urls else "—"),
        "api_title": all_intg[0].name if len(all_intg) == 1 else f"{len(all_intg)} integrations",
        "last_sync": last_sync,
        "registered_with_agenttrust": _registered_with_at,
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


# ── Flat tool routes (used by the management UI) ─────────────────────────────

def _find_tool(tool_name: str):
    """Find (integration_id, tool) by name across all integrations."""
    for intg in integrations.get_all():
        for t in intg.tools:
            if t.name == tool_name:
                return intg.id, t
    return None, None


@app.post("/tools/{tool_name}/toggle")
async def toggle_tool_flat(tool_name: str):
    iid, _ = _find_tool(tool_name)
    if not iid:
        raise HTTPException(404, f"Tool '{tool_name}' not found")
    tool = integrations.toggle_tool(iid, tool_name)
    tool_selector.invalidate(tool_name)
    asyncio.create_task(_register_with_agenttrust())
    return tool.to_dict()


@app.post("/tools/{tool_name}/sensitivity")
async def set_sensitivity_flat(tool_name: str, body: SensitivityUpdate):
    allowed = {"public", "internal", "confidential", "restricted"}
    if body.sensitivity not in allowed:
        raise HTTPException(400, f"Must be one of: {allowed}")
    iid, _ = _find_tool(tool_name)
    if not iid:
        raise HTTPException(404, "Tool not found")
    tool = integrations.set_tool_sensitivity(iid, tool_name, body.sensitivity)
    return tool.to_dict()


class FlowNotesUpdate(BaseModel):
    flow_notes: str = ""


@app.post("/tools/{tool_name}/flow-notes")
async def set_flow_notes_flat(tool_name: str, body: FlowNotesUpdate):
    iid, _ = _find_tool(tool_name)
    if not iid:
        raise HTTPException(404, f"Tool '{tool_name}' not found")
    tool = integrations.set_tool_flow_notes(iid, tool_name, body.flow_notes)
    asyncio.create_task(_register_with_agenttrust())
    return tool.to_dict()


class CustomPromptUpdate(BaseModel):
    custom_prompt: str = ""


@app.post("/integrations/{integration_id}/custom-prompt")
async def set_integration_custom_prompt(integration_id: str, body: CustomPromptUpdate):
    intg = integrations.set_custom_prompt(integration_id, body.custom_prompt)
    if not intg:
        raise HTTPException(404, "Integration not found")
    asyncio.create_task(_register_with_agenttrust())
    return intg.to_dict()


class TestRequest(BaseModel):
    params: dict[str, Any] = {}


@app.post("/tools/{tool_name}/test")
async def test_tool(tool_name: str, body: TestRequest):
    _, tool = _find_tool(tool_name)
    if not tool:
        raise HTTPException(404, f"Tool '{tool_name}' not found or disabled")
    result = await execute_tool(tool, body.params)
    return result


@app.post("/sync")
async def sync_all():
    for intg in integrations.get_all():
        asyncio.create_task(_discover_integration(intg.id))
    asyncio.create_task(_register_with_agenttrust())
    return {"message": "Sync started"}


# ── Query (main endpoint — SDK points here) ───────────────────────────────────

class QueryRequest(BaseModel):
    question: str
    user_id: str = "anonymous"
    user_role: str = "guest"
    user_email: str = ""
    user_name: str = ""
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
        user_email=body.user_email,
        user_name=body.user_name,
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
