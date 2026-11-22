"""
Async audit log sender — ships events to AgentTrust cloud in background.
Never blocks the query response.
"""
import asyncio
import json
from collections import deque
from datetime import datetime, timezone

import httpx

_queue: deque = deque(maxlen=1000)  # buffer up to 1000 events if cloud is unreachable
_at_url = ""
_token = ""


def configure(at_url: str, token: str):
    global _at_url, _token
    _at_url = at_url
    _token = token


def log(event_type: str, payload: dict):
    """Enqueue an audit event (non-blocking)."""
    _queue.append({
        "event_type": event_type,
        "payload": payload,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })


async def flush():
    """Ship all queued events to cloud. Called periodically by background task."""
    if not _queue or not _at_url or not _token:
        return
    batch = []
    while _queue:
        batch.append(_queue.popleft())
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            await client.post(
                f"{_at_url}/v1/audit/batch",
                json={"events": batch},
                headers={"Authorization": f"Bearer {_token}"},
            )
    except Exception as e:
        # Put events back if cloud is unreachable
        for event in reversed(batch):
            _queue.appendleft(event)
        print(f"[audit] Flush failed ({len(batch)} events requeued): {e}")


async def background_flush_loop():
    """Flush every 10 seconds."""
    while True:
        await asyncio.sleep(10)
        await flush()
