import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .config import settings
from .discovery import fetch_spec, spec_to_tools
from .executor import execute_tool
from . import tool_store

_registered = False
_spec_title = "Unknown API"
_spec_version = ""
_last_sync: str | None = None


async def _discover_and_register() -> None:
    global _registered, _spec_title, _spec_version, _last_sync

    print(f"[bridge] Discovering OpenAPI spec at {settings.api_url}…")
    spec = await fetch_spec()
    if not spec:
        print("[bridge] ⚠ No OpenAPI spec found — start the bridge UI and add tools manually")
        return

    info = spec.get("info", {})
    _spec_title = info.get("title", "API")
    _spec_version = info.get("version", "")

    tools = spec_to_tools(spec)
    tool_store.set_tools(tools)

    from datetime import datetime, timezone
    _last_sync = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    print(f"[bridge] ✓ Discovered {len(tools)} tools from {_spec_title}")

    if settings.at_token and settings.at_url:
        await _register_with_agenttrust()


async def _register_with_agenttrust() -> None:
    global _registered
    tools_payload = [t.to_dict() for t in tool_store.enabled_tools()]
    payload = {
        "api_url": settings.api_url,
        "api_title": _spec_title,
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
                _registered = True
                print(f"[bridge] ✓ Registered with AgentTrust ({len(tools_payload)} tools)")
            else:
                print(f"[bridge] ✗ Registration failed: HTTP {resp.status_code}")
    except Exception as exc:
        print(f"[bridge] ✗ Could not reach AgentTrust: {exc}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    tool_store.load_initial()
    asyncio.create_task(_discover_and_register())
    yield


app = FastAPI(title="AgentTrust Bridge", lifespan=lifespan)


# ── UI ────────────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def ui():
    ui_path = Path(__file__).parent / "ui" / "index.html"
    return HTMLResponse(ui_path.read_text())


# ── Status ────────────────────────────────────────────────────────────────────

@app.get("/status")
async def status():
    tools = tool_store.get_all()
    return {
        "api_url": settings.api_url,
        "api_title": _spec_title,
        "api_version": _spec_version,
        "registered_with_agenttrust": _registered,
        "agenttrust_url": settings.at_url,
        "last_sync": _last_sync,
        "total_tools": len(tools),
        "enabled_tools": sum(1 for t in tools if t.enabled),
    }


# ── Tools ─────────────────────────────────────────────────────────────────────

@app.get("/tools")
async def list_tools():
    tools = tool_store.get_all()
    by_category: dict[str, list] = {}
    for t in sorted(tools, key=lambda x: (x.category, x.name)):
        by_category.setdefault(t.category, []).append(t.to_dict())
    return {"tools": by_category, "total": len(tools)}


@app.post("/tools/{name}/toggle")
async def toggle_tool(name: str):
    tool = tool_store.toggle(name)
    if not tool:
        raise HTTPException(404, f"Tool '{name}' not found")
    # Re-register with updated tool list
    if settings.at_token:
        asyncio.create_task(_register_with_agenttrust())
    return tool.to_dict()


class SensitivityUpdate(BaseModel):
    sensitivity: str


@app.post("/tools/{name}/sensitivity")
async def set_sensitivity(name: str, body: SensitivityUpdate):
    allowed = {"public", "internal", "confidential", "restricted"}
    if body.sensitivity not in allowed:
        raise HTTPException(400, f"sensitivity must be one of: {allowed}")
    tool = tool_store.set_sensitivity(name, body.sensitivity)
    if not tool:
        raise HTTPException(404, f"Tool '{name}' not found")
    return tool.to_dict()


# ── Sync ──────────────────────────────────────────────────────────────────────

@app.post("/sync")
async def sync():
    asyncio.create_task(_discover_and_register())
    return {"message": "Sync started"}


# ── Test ──────────────────────────────────────────────────────────────────────

class TestRequest(BaseModel):
    params: dict[str, Any] = {}


@app.post("/tools/{name}/test")
async def test_tool(name: str, body: TestRequest):
    tool = tool_store.get(name)
    if not tool:
        raise HTTPException(404, f"Tool '{name}' not found")
    result = await execute_tool(tool, body.params)
    return result


# ── Execute (called by AgentTrust) ────────────────────────────────────────────

class ExecuteRequest(BaseModel):
    tool: str
    params: dict[str, Any] = {}
    request_id: str = ""


@app.post("/execute")
async def execute(body: ExecuteRequest):
    tool = tool_store.get(body.tool)
    if not tool:
        raise HTTPException(404, f"Tool '{body.tool}' not found")
    if not tool.enabled:
        raise HTTPException(403, f"Tool '{body.tool}' is disabled")

    result = await execute_tool(tool, body.params)
    return {
        "request_id": body.request_id,
        "tool": body.tool,
        "sensitivity": tool.sensitivity,
        **result,
    }
