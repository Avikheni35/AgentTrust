"""
Policy bundle — signs and publishes policy rules to bridge containers.
Bridges fetch this once on startup and cache it locally.
Policy checks then run entirely inside the bridge with no cloud round-trip.
"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import UserContext, get_current_user, require_role
from app.db.database import get_db
from app.db.models import Tenant

router = APIRouter(prefix="/policy-bundle", tags=["Policy Bundle"])

# In-memory cache per tenant — write-through to DB on every update
_bundles: dict[str, dict] = {}


async def _load_from_db(tenant_id: str, db: AsyncSession) -> dict:
    """Load bundle from DB, falling back to defaults if not persisted yet."""
    result = await db.execute(select(Tenant.policy_bundle).where(Tenant.id == tenant_id))
    stored = result.scalar_one_or_none()
    if stored:
        _bundles[tenant_id] = stored
        return stored
    return _DEFAULT_BUNDLE.copy()


async def _save_to_db(tenant_id: str, bundle: dict, db: AsyncSession) -> None:
    """Persist bundle to Tenant row and update in-memory cache."""
    result = await db.execute(select(Tenant).where(Tenant.id == tenant_id))
    tenant = result.scalar_one_or_none()
    if tenant:
        tenant.policy_bundle = bundle
        await db.commit()
    _bundles[tenant_id] = bundle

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
async def get_bundle(user: UserContext = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Bridge fetches this on startup. Returns policy bundle for this tenant (DB-persisted)."""
    bundle = _bundles.get(user.tenant_id)
    if bundle is None:
        bundle = await _load_from_db(user.tenant_id, db)
    return bundle


@router.put("")
async def update_bundle(
    body: BundleUpdate,
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    """Admin updates the policy bundle. Persists to DB and pushes to bridge immediately."""
    from app.api.bridge_tunnel import push_policy_bundle
    current = _bundles.get(user.tenant_id)
    if current is None:
        current = await _load_from_db(user.tenant_id, db)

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
    await _save_to_db(user.tenant_id, current, db)
    await push_policy_bundle(user.tenant_id, current)
    return current


@router.post("/role-access")
async def set_role_access(
    body: RoleAccessUpdate,
    user: UserContext = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    """Quick endpoint to set a single role's max sensitivity level. Persists to DB and pushes to bridge."""
    from app.api.bridge_tunnel import push_policy_bundle
    if body.max_sensitivity not in _SENSITIVITY_LEVELS:
        from fastapi import HTTPException
        raise HTTPException(400, f"Must be one of: {_SENSITIVITY_LEVELS}")

    bundle = _bundles.get(user.tenant_id)
    if bundle is None:
        bundle = await _load_from_db(user.tenant_id, db)
    bundle.setdefault("role_access", {})[body.role] = body.max_sensitivity
    bundle["version"] = bundle.get("version", 0) + 1
    await _save_to_db(user.tenant_id, bundle, db)
    await push_policy_bundle(user.tenant_id, bundle)
    return bundle


@router.get("/roles")
async def get_role_matrix(user: UserContext = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Returns current role → sensitivity mapping for the UI."""
    bundle = _bundles.get(user.tenant_id)
    if bundle is None:
        bundle = await _load_from_db(user.tenant_id, db)
    return {
        "role_access": bundle.get("role_access", {}),
        "approval_roles": bundle.get("approval_roles", {}),
        "sensitivity_levels": _SENSITIVITY_LEVELS,
    }
