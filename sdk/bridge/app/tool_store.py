"""
Persists tool state (enabled/disabled, sensitivity) to a JSON file.
State survives container restarts.
"""
import json
import os
from typing import Any

from .config import settings
from .models import Tool

_tools: dict[str, Tool] = {}


def _load() -> None:
    path = settings.tool_state_file
    if not os.path.exists(path):
        return
    try:
        with open(path) as f:
            data: dict[str, Any] = json.load(f)
        for name, tool_data in data.items():
            _tools[name] = Tool.from_dict(tool_data)
    except Exception:
        pass


def _save() -> None:
    path = settings.tool_state_file
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump({name: t.to_dict() for name, t in _tools.items()}, f, indent=2)


def load_initial() -> None:
    _load()


def set_tools(tools: list[Tool]) -> None:
    """
    Merge newly discovered tools with saved state.
    Preserves enabled/sensitivity settings for existing tools.
    """
    for tool in tools:
        if tool.name in _tools:
            # Preserve user's settings, update everything else
            existing = _tools[tool.name]
            tool.enabled = existing.enabled
            tool.sensitivity = existing.sensitivity
        _tools[tool.name] = tool
    _save()


def get_all() -> list[Tool]:
    return list(_tools.values())


def get(name: str) -> Tool | None:
    return _tools.get(name)


def toggle(name: str) -> Tool | None:
    tool = _tools.get(name)
    if not tool:
        return None
    tool.enabled = not tool.enabled
    _save()
    return tool


def set_sensitivity(name: str, sensitivity: str) -> Tool | None:
    tool = _tools.get(name)
    if not tool:
        return None
    tool.sensitivity = sensitivity
    _save()
    return tool


def enabled_tools() -> list[Tool]:
    return [t for t in _tools.values() if t.enabled]
