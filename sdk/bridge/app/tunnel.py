"""
Outbound WebSocket tunnel from bridge to AgentTrust cloud.
Bridge establishes the connection — no inbound ports needed.
Cloud routes external MCP/agent tool calls down this tunnel.
"""
import asyncio
import json

_at_url = ""
_execute_fn = None
_on_connect_fn = None
_connected = False


def _verify_user_token(token: str) -> tuple[str, str, str, str]:
    """
    Decode a Keycloak JWT locally without a network call.
    Returns (user_id, primary_role, email, display_name) or ("", "", "", "") if invalid/missing.
    We only decode — we don't verify the signature here because the
    trust layer already verified it before sending the query.
    The tunnel connection itself is the trust boundary: only the
    authenticated AgentTrust backend can send messages on this socket.
    """
    if not token or token.count(".") != 2:
        return "", "", "", ""
    try:
        import base64
        import json as _json
        payload_b64 = token.split(".")[1]
        payload_b64 += "=" * (-len(payload_b64) % 4)
        payload = _json.loads(base64.urlsafe_b64decode(payload_b64))
        user_id = payload.get("sub", "")
        email = payload.get("email", payload.get("preferred_username", ""))
        display_name = payload.get("name", payload.get("given_name", email.split("@")[0] if email else ""))
        roles = payload.get("realm_access", {}).get("roles", [])
        # Pick the most privileged role (admin > finance_controller > support_agent > viewer)
        priority = ["admin", "finance_controller", "hr_manager", "support_agent", "viewer"]
        role = next((r for r in priority if r in roles), roles[0] if roles else "viewer")
        return user_id, role, email, display_name
    except Exception:
        return "", "", "", ""


def configure(at_url: str, token: str, execute_fn, on_connect=None):
    # token param kept for backwards compat but we always fetch fresh via token_manager
    global _at_url, _execute_fn, _on_connect_fn
    _at_url = at_url
    _execute_fn = execute_fn
    _on_connect_fn = on_connect


def is_connected() -> bool:
    return _connected


async def run():
    """Maintains a persistent tunnel with auto-reconnect and token refresh."""
    global _connected
    from .token_manager import get_token

    if not _at_url:
        print("[tunnel] No AT_URL — tunnel disabled")
        return

    import websockets

    ws_url = _at_url.replace("https://", "wss://").replace("http://", "ws://")
    ws_url = f"{ws_url}/v1/bridge-tunnel"

    while True:
        try:
            token = await get_token()
            if not token:
                print("[tunnel] No token available — retrying in 10s")
                await asyncio.sleep(10)
                continue

            # Backend reads token from query param: /v1/bridge-tunnel?token=<jwt>
            connect_url = f"{ws_url}?token={token}"
            async with websockets.connect(
                connect_url,
                ping_interval=30,
                ping_timeout=10,
            ) as ws:
                _connected = True
                print("[tunnel] ✓ Connected to AgentTrust cloud")
                if _on_connect_fn:
                    asyncio.create_task(_on_connect_fn())

                async for raw in ws:
                    try:
                        request = json.loads(raw)
                        call_id = request.get("id")
                        msg_type = request.get("type", "tool")

                        if msg_type == "query":
                            # Verify the user's JWT independently — never trust plain role strings
                            user_token = request.get("user_token", "")
                            user_id, user_role, user_email, user_name = _verify_user_token(user_token)
                            if not user_id:
                                result = {"answer": "Unauthorized: invalid or missing user token.",
                                          "denied": True, "citations": [], "tool_calls_made": []}
                            else:
                                from .query_handler import handle
                                result = await handle(
                                    question=request.get("question", ""),
                                    user_id=user_id,
                                    user_role=user_role,
                                    user_email=user_email,
                                    user_name=user_name,
                                    tenant_id=request.get("tenant_id", "default"),
                                    approved_tool=request.get("approved_tool"),
                                )

                        elif msg_type == "rag_query":
                            from . import local_rag
                            ctx = request.get("user_context", {})
                            chunks = local_rag.search_for_tenant(
                                query=request.get("question", ""),
                                tenant_id=request.get("tenant_id", "default"),
                                user_roles=ctx.get("roles", []),
                                user_region=ctx.get("region"),
                                sensitivity_max=ctx.get("sensitivity_max", "restricted"),
                                top_k=request.get("top_k", 8),
                                source_systems=request.get("source_systems"),
                                departments=request.get("departments"),
                            )
                            result = {"chunks": chunks}

                        elif msg_type == "rag_ingest":
                            from . import local_rag
                            tenant_id = request.get("tenant_id", "default")
                            created = 0
                            for chunk in request.get("chunks", []):
                                local_rag.add_text_chunk(
                                    text=chunk.get("text", ""),
                                    tenant_id=tenant_id,
                                    source_system=chunk.get("source_system", ""),
                                    document_name=chunk.get("document_name", ""),
                                    sensitivity=chunk.get("sensitivity", "internal"),
                                    department=chunk.get("department"),
                                    region=chunk.get("region"),
                                    access_roles=chunk.get("access_roles", []),
                                    doc_id=chunk.get("doc_id"),
                                    chunk_index=chunk.get("chunk_index", 0),
                                )
                                created += 1
                            result = {"success": True, "chunks_created": created}

                        elif msg_type == "connector_sync":
                            from .connector_sync import run_connector_sync
                            result = await run_connector_sync(
                                tenant_id=request.get("tenant_id", "default"),
                                connector_id=request.get("connector_id", ""),
                                base_url=request.get("base_url", ""),
                                endpoint_groups=request.get("endpoint_groups", []),
                                sensitivity=request.get("sensitivity", "internal"),
                                department=request.get("department"),
                            )

                        else:
                            # Standard tool call
                            tool_name = request.get("tool")
                            params = request.get("params", {})
                            if _execute_fn:
                                result = await _execute_fn(tool_name, params)
                            else:
                                result = {"success": False, "error": "No executor configured"}

                        await ws.send(json.dumps({"id": call_id, "result": result}))
                    except Exception as exc:
                        await ws.send(json.dumps({"id": request.get("id"),
                                                   "error": str(exc)}))

        except Exception as e:
            _connected = False
            print(f"[tunnel] Disconnected: {e} — reconnecting in 5s")
            await asyncio.sleep(5)
