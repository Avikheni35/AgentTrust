"""
Multi-integration store — each integration is one target API
with its own auth and discovered tools.
"""
import json
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .models import Tool


@dataclass
class AuthConfig:
    type: str = "api_key"          # api_key | bearer | basic | jwt_login | none
    api_key: str = ""
    api_key_header: str = "X-API-Key"
    bearer_token: str = ""
    username: str = ""
    password: str = ""
    username_field: str = "email"
    login_path: str = "/api/auth/login"
    token_field: str = "accessToken"
    login_extra: dict = field(default_factory=dict)  # extra fields sent in login body (e.g. tenantCode)


@dataclass
class Integration:
    id: str
    name: str
    url: str
    auth: AuthConfig
    spec_url: str = ""
    enabled: bool = True
    last_sync: str | None = None
    tools: list[Tool] = field(default_factory=list)
    custom_prompt: str = ""   # developer-authored LLM context appended to system prompt

    def to_dict(self) -> dict:
        d = asdict(self)
        d["tools"] = [t.to_dict() for t in self.tools]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Integration":
        tools = [Tool.from_dict(t) for t in d.pop("tools", [])]
        auth = AuthConfig(**d.pop("auth", {}))
        return cls(**d, auth=auth, tools=tools)


_STATE_FILE = Path("/data/integrations.json")
_integrations: dict[str, Integration] = {}


def load_initial():
    if _STATE_FILE.exists():
        try:
            data = json.loads(_STATE_FILE.read_text())
            for item in data:
                intg = Integration.from_dict(item)
                _integrations[intg.id] = intg
            print(f"[integrations] Loaded {len(_integrations)} integrations")
        except Exception as e:
            print(f"[integrations] Failed to load state: {e}")


def _save():
    _STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    _STATE_FILE.write_text(json.dumps([i.to_dict() for i in _integrations.values()], indent=2))


def get_all() -> list[Integration]:
    return list(_integrations.values())


def get(integration_id: str) -> Integration | None:
    return _integrations.get(integration_id)


def add(name: str, url: str, auth: AuthConfig, spec_url: str = "", integration_id: str = "") -> Integration:
    intg = Integration(
        id=integration_id or str(uuid.uuid4())[:8],
        name=name,
        url=url,
        auth=auth,
        spec_url=spec_url,
    )
    _integrations[intg.id] = intg
    _save()
    return intg


def update_tools(integration_id: str, tools: list[Tool], last_sync: str):
    intg = _integrations.get(integration_id)
    if not intg:
        return
    # Preserve user settings (enabled, sensitivity, flow_notes) for existing tools
    existing = {t.name: t for t in intg.tools}
    for t in tools:
        if t.name in existing:
            t.enabled = existing[t.name].enabled
            t.sensitivity = existing[t.name].sensitivity
            t.flow_notes = existing[t.name].flow_notes
    intg.tools = tools
    intg.last_sync = last_sync
    _save()


def toggle_tool(integration_id: str, tool_name: str) -> Tool | None:
    intg = _integrations.get(integration_id)
    if not intg:
        return None
    for t in intg.tools:
        if t.name == tool_name:
            t.enabled = not t.enabled
            _save()
            return t
    return None


def set_tool_sensitivity(integration_id: str, tool_name: str, sensitivity: str) -> Tool | None:
    intg = _integrations.get(integration_id)
    if not intg:
        return None
    for t in intg.tools:
        if t.name == tool_name:
            t.sensitivity = sensitivity
            _save()
            return t
    return None


def set_tool_flow_notes(integration_id: str, tool_name: str, notes: str) -> Tool | None:
    intg = _integrations.get(integration_id)
    if not intg:
        return None
    for t in intg.tools:
        if t.name == tool_name:
            t.flow_notes = notes
            _save()
            return t
    return None


def set_custom_prompt(integration_id: str, prompt: str) -> Integration | None:
    intg = _integrations.get(integration_id)
    if not intg:
        return None
    intg.custom_prompt = prompt
    _save()
    return intg


def remove(integration_id: str):
    _integrations.pop(integration_id, None)
    _save()


def all_enabled_tools() -> list[tuple[str, Tool]]:
    """Returns (integration_id, tool) for every enabled tool across all integrations."""
    result = []
    for intg in _integrations.values():
        if intg.enabled:
            for t in intg.tools:
                if t.enabled:
                    result.append((intg.id, t))
    return result
