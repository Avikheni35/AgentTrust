# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Development commands

### Start the full stack
```bash
docker compose up --build
```

### After starting, seed Keycloak (run once):
```bash
docker compose exec keycloak python /opt/keycloak/setup.py
```

### Frontend (Next.js)
```bash
cd frontend
npm run dev      # dev server at http://localhost:3000
npm run build    # production build
npm run lint     # ESLint
```

### Backend (FastAPI)
The backend runs inside Docker. To run it locally (requires a Postgres + Redis connection in `.env`):
```bash
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

### Services and ports
| Service | URL |
|---|---|
| App | http://localhost:3000 |
| API | http://localhost:8000 |
| API docs (Swagger) | http://localhost:8000/docs |
| Keycloak admin | http://localhost:8080 |

**Route prefix note**: FastAPI mounts all routes under `/v1` (e.g. `POST /v1/query`). Nginx rewrites `/api/*` → `/v1/*`, so the frontend's `lib/api.ts` uses `/api` as its base. When testing the API directly, use `/v1`.

## Environment setup

Copy `.env.example` to `.env` and set at minimum:
- `OPENAI_API_KEY` — required for RAG and agent runs
- `KEYCLOAK_CLIENT_SECRET` — set to a real value in production

All service URLs in `.env.example` use Docker Compose internal hostnames (`postgres`, `redis`, `keycloak`). Change them to `localhost` equivalents when running services outside Docker.

Additional configurable env vars (with defaults):
- `OPENAI_LLM_MODEL` — `gpt-4o-mini`
- `OPENAI_EMBEDDING_MODEL` — `text-embedding-3-small`
- `OPENAI_EMBEDDING_DIMENSIONS` — `1536`
- `MAX_RETRIEVAL_CHUNKS` — `8`

In local development, JWT claims without a `tenant_id` field resolve to `"default"` (`auth/dependencies.py:50`). The default tenant is auto-created on startup (`main.py:_seed_default_tenant`).

## Architecture

AgentTrust is a multi-tenant AI trust layer. Every AI agent query flows through: **RAG retrieval → LLM generation → policy evaluation → audit log**. The LangGraph agent graph in `backend/app/agents/orchestrator.py` wires these nodes together.

### Backend (`backend/app/`)

| Module | Purpose |
|---|---|
| `agents/orchestrator.py` | LangGraph state machine: retrieve → generate → policy_check → complete/await_approval |
| `api/` | FastAPI routers: agents, audit, approvals, connectors, documents, query |
| `auth/` | Keycloak JWT validation; `UserContext` carries `user_id`, `tenant_id`, `roles` |
| `policies/engine.py` | ABAC/RBAC policy evaluator; returns `ALLOW`, `DENY`, or `REQUIRE_APPROVAL` |
| `rag/` | Document ingestion (chunking + embeddings) and retrieval (pgvector similarity search) |
| `audit/service.py` | Append-only event log with SHA-256 hash chain for tamper detection |
| `connectors/` | Generic REST connector framework: `discovery.py` (OpenAPI spec parsing), `sync.py` (paginated fetch + RAG indexing) |
| `db/models.py` | SQLAlchemy models; every table has `tenant_id` for multi-tenancy |

### Frontend (`frontend/src/`)

| Path | Purpose |
|---|---|
| `app/` | Next.js App Router pages: chat, approvals, documents, audit, connectors |
| `lib/api.ts` | Typed API client for all backend endpoints |
| `lib/auth.tsx` | Keycloak-js auth context; `useAuth()` returns `{ token, user, logout }` |
| `lib/types.ts` | Shared TypeScript types (Connector, Document, AuditEvent, etc.) |
| `components/` | Sidebar and shared UI components |

### Adding a new API route

1. Add a router file in `backend/app/api/`.
2. Inject auth with `user: UserContext = Depends(get_current_user)` or the role-gated variant `Depends(require_role("admin"))` from `app.auth.dependencies`.
3. Register the router in `backend/app/main.py` with `app.include_router(..., prefix="/v1")`.
4. Add typed client functions to `frontend/src/lib/api.ts` using the `request<T>()` helper.

### Policy rules JSON schema

Policies stored in `policies.rules` follow this shape:
```json
{
  "action": "approve_invoice",
  "conditions": [
    { "source": "action_data", "field": "amount", "operator": "greater_than", "value": 10000 },
    { "source": "user",        "field": "role",   "operator": "in",           "value": ["finance_controller"] }
  ]
}
```
`source: "user"` maps to `{ role, department, region }` from the JWT; `source: "action_data"` maps to the `action_data` dict passed by the orchestrator. Supported operators: `equals`, `not_equals`, `greater_than`, `less_than`, `in`, `not_in`, `contains`. Higher `priority` values match first.

### Tests

There are currently no automated tests in this repository.

### Key design constraints

**Multi-tenancy**: every DB query must scope to `tenant_id`. The SQLAlchemy models all carry this field; never query without it.

**Audit immutability**: `audit/service.py` builds a SHA-256 hash chain. Each event stores `previous_hash`, creating a tamper-evident log. Do not add update or delete paths to `AuditEvent`.

**RAG relevance threshold**: chunks with cosine similarity below 0.4 are excluded from policy evaluation (`rag/retrieval.py`). This prevents low-relevance sensitive chunks from blocking unrelated queries.

**Policy engine flow**: the agent orchestrator calls the policy engine only when a `planned_action` is present in the request. Read-only RAG queries skip policy evaluation and go straight to `complete`.

**Connector sync**: `connectors/sync.py` handles pagination generically (cursor, page-based, offset-based) and re-indexes records into the RAG store. Auth types supported: `api_key`, `bearer`, `basic`, `oauth2`, `jwt_login`.

### Infrastructure
- **Nginx** (`infrastructure/nginx/`) — reverse proxy; routes `/api` to FastAPI, everything else to Next.js
- **Keycloak** (`infrastructure/keycloak/`) — SSO, RBAC; realm `agenttrust` with roles: `admin`, `support_agent`, `finance_controller`
- **PostgreSQL + pgvector** — single database for all data including vector embeddings
- **Redis** — session and policy caching
