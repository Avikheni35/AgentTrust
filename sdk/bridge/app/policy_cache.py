"""
Local policy enforcement using a signed bundle fetched from AgentTrust cloud.
Policy checks run entirely offline — no cloud call per query.
Bundle is refreshed on startup and whenever the admin updates policies.
"""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

_CACHE_FILE = Path("/data/policy_bundle.json")

_SENSITIVITY_RANK = {"public": 0, "internal": 1, "confidential": 2, "restricted": 3}

_bundle: dict = {
    "version": 0,
    "role_access": {},   # role → max sensitivity level
    "rules": [],         # explicit ALLOW/DENY/REQUIRE_APPROVAL rules
    "default_decision": "ALLOW",
}


def load():
    global _bundle
    if _CACHE_FILE.exists():
        try:
            _bundle = json.loads(_CACHE_FILE.read_text())
            print(f"[policy] Loaded bundle v{_bundle.get('version', 0)}")
        except Exception as e:
            print(f"[policy] Failed to load bundle: {e}")


async def sync_from_cloud(at_url: str, token: str) -> bool:
    """Fetch signed policy bundle from AgentTrust cloud."""
    import httpx
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(
                f"{at_url}/v1/policy-bundle",
                headers={"Authorization": f"Bearer {token}"},
            )
            if resp.status_code == 200:
                new_bundle = resp.json()
                _update(new_bundle)
                return True
            return False
    except Exception as e:
        print(f"[policy] Bundle sync failed: {e}")
        return False


def _update(new_bundle: dict):
    global _bundle
    _bundle = new_bundle
    _CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    _CACHE_FILE.write_text(json.dumps(_bundle, indent=2))
    print(f"[policy] Bundle updated to v{_bundle.get('version', 0)}")


def check(user_role: str, tool_name: str, tool_sensitivity: str) -> str:
    """
    Returns: ALLOW | DENY | REQUIRE_APPROVAL

    Evaluation order:
    1. Explicit rules (most specific first)
    2. Role → max sensitivity mapping
    3. Default decision
    """
    # 1. Check explicit rules
    for rule in _bundle.get("rules", []):
        if _rule_matches(rule, user_role, tool_name, tool_sensitivity):
            return rule.get("decision", "DENY")

    # 2. Role → max sensitivity mapping
    role_access = _bundle.get("role_access", {})
    max_allowed = role_access.get(user_role) or role_access.get("*", "public")
    tool_rank = _SENSITIVITY_RANK.get(tool_sensitivity, 3)
    allowed_rank = _SENSITIVITY_RANK.get(max_allowed, 0)

    if tool_rank > allowed_rank:
        # Check if there's an approval path
        approval_roles = _bundle.get("approval_roles", {})
        approver = approval_roles.get(tool_sensitivity)
        if approver:
            return "REQUIRE_APPROVAL"
        return "DENY"

    # 3. Default
    return _bundle.get("default_decision", "ALLOW")


def _rule_matches(rule: dict, role: str, tool_name: str, sensitivity: str) -> bool:
    if "role" in rule and rule["role"] not in ("*", role):
        return False
    if "tool" in rule and rule["tool"] not in ("*", tool_name):
        return False
    if "sensitivity" in rule and rule["sensitivity"] not in ("*", sensitivity):
        return False
    return True


def get_approver_role(tool_sensitivity: str) -> str | None:
    return _bundle.get("approval_roles", {}).get(tool_sensitivity)


def bundle_version() -> int:
    return _bundle.get("version", 0)


def is_loaded() -> bool:
    return bool(_bundle.get("role_access") or _bundle.get("rules"))
