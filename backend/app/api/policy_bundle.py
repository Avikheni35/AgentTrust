"""
Policy bundle — signs and publishes policy rules to bridge containers.
Bridges fetch this once on startup and cache it locally.
Policy checks then run entirely inside the bridge with no cloud round-trip.
"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import UserContext, get_current_user, require_role
from app.db.database import get_db

router = APIRouter(prefix="/policy-bundle", tags=["Policy Bundle"])

# In-memory bundle store per tenant (upgradeable to Redis/DB)
_bundles: dict[str, dict] = {}

_SENSITIVITY_LEVELS = ["public", "internal", "confidential", "restricted"]

# Default bundle — all roles get "public" access, restricted needs approval
_DEFAULT_BUNDLE = {
    "version": 1,
    "role_access": {
        "admin":               "restricted",
        "hr_manager":          "restricted",
        "finance_controller":  "confidential",
        "support_agent":       "internal",
        "guest":               "public",
        "*":                   "public",
    },
    "approval_roles": {
        "restricted":   "admin",
        "confidential": "admin",
    },
    "rules": [],
    "default_decision": "ALLOW",
}


# ── Models ────────────────────────────────────────────────────────────────────

class RoleAccessUpdate(BaseModel):
    role: str
    max_sensitivity: str   # public | internal | confidential | restricted


class PolicyRule(BaseModel):
    role: str = "*"
    tool: str = "*"
    sensitivity: str = "*"
    decision: str          # ALLOW | DENY | REQUIRE_APPROVAL


class BundleUpdate(BaseModel):
    role_access: dict[str, str] | None = None
    rules: list[PolicyRule] | None = None
    approval_roles: dict[str, str] | None = None
    default_decision: str | None = None


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("")
async def get_bundle(user: UserContext = Depends(get_current_user)):
    """Bridge fetches this on startup. Returns signed policy bundle for this tenant."""
    bundle = _bundles.get(user.tenant_id, _DEFAULT_BUNDLE.copy())
    return bundle


@router.put("")
async def update_bundle(
    body: BundleUpdate,
    user: UserContext = Depends(require_role("admin")),
):
    """Admin updates the policy bundle. Pushes changes to bridge immediately."""
    from app.api.bridge_tunnel import push_policy_bundle
    current = _bundles.get(user.tenant_id, _DEFAULT_BUNDLE.copy())

    if body.role_access is not None:
        for role, sensitivity in body.role_access.items():
            if sensitivity not in _SENSITIVITY_LEVELS:
                from fastapi import HTTPException
                raise HTTPException(400, f"Invalid sensitivity: {sensitivity}")
        current["role_access"] = {**current.get("role_access", {}), **body.role_access}

    if body.rules is not None:
        current["rules"] = [r.model_dump() for r in body.rules]

    if body.approval_roles is not None:
        current["approval_roles"] = body.approval_roles

    if body.default_decision is not None:
        current["default_decision"] = body.default_decision

    current["version"] = current.get("version", 0) + 1
    _bundles[user.tenant_id] = current
    await push_policy_bundle(user.tenant_id, current)
    return current


@router.post("/role-access")
async def set_role_access(
    body: RoleAccessUpdate,
    user: UserContext = Depends(require_role("admin")),
):
    """Quick endpoint to set a single role's max sensitivity level. Pushes to bridge immediately."""
    from app.api.bridge_tunnel import push_policy_bundle
    if body.max_sensitivity not in _SENSITIVITY_LEVELS:
        from fastapi import HTTPException
        raise HTTPException(400, f"Must be one of: {_SENSITIVITY_LEVELS}")

    bundle = _bundles.get(user.tenant_id, _DEFAULT_BUNDLE.copy())
    bundle.setdefault("role_access", {})[body.role] = body.max_sensitivity
    bundle["version"] = bundle.get("version", 0) + 1
    _bundles[user.tenant_id] = bundle
    await push_policy_bundle(user.tenant_id, bundle)
    return bundle


@router.get("/roles")
async def get_role_matrix(user: UserContext = Depends(get_current_user)):
    """Returns current role → sensitivity mapping for the UI."""
    bundle = _bundles.get(user.tenant_id, _DEFAULT_BUNDLE.copy())
    return {
        "role_access": bundle.get("role_access", {}),
        "approval_roles": bundle.get("approval_roles", {}),
        "sensitivity_levels": _SENSITIVITY_LEVELS,
    }
