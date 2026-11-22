"""
Outbound WebSocket tunnel from bridge to AgentTrust cloud.
Bridge establishes the connection — no inbound ports needed.
Cloud routes external MCP/agent tool calls down this tunnel.
"""
import asyncio
import json

_at_url = ""
_token = ""
_execute_fn = None
_connected = False


def configure(at_url: str, token: str, execute_fn):
    global _at_url, _token, _execute_fn
    _at_url = at_url
    _token = token
    _execute_fn = execute_fn


def is_connected() -> bool:
    return _connected


async def run():
    """Maintains a persistent tunnel with auto-reconnect."""
    global _connected
    if not _at_url or not _token:
        print("[tunnel] No AT_URL or AT_TOKEN — tunnel disabled")
        return

    import websockets

    ws_url = _at_url.replace("https://", "wss://").replace("http://", "ws://")
    ws_url = f"{ws_url}/v1/bridge-tunnel"

    while True:
        try:
            async with websockets.connect(
                ws_url,
                extra_headers={"Authorization": f"Bearer {_token}"},
                ping_interval=30,
                ping_timeout=10,
            ) as ws:
                _connected = True
                print("[tunnel] ✓ Connected to AgentTrust cloud")

                async for raw in ws:
                    try:
                        request = json.loads(raw)
                        call_id = request.get("id")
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
