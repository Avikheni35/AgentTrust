# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Development commands

### Start the full stack
```bash
docker compose up --build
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
| Keycloak admin (optional) | http://localhost:8080 |
| Bridge MCP server | http://localhost:7700/mcp |

**Route prefix note**: FastAPI mounts all routes under `/v1` (e.g. `POST /v1/query`). Nginx rewrites `/api/*` → `/v1/*`, so the frontend's `lib/api.ts` uses `/api` as its base. When testing the API directly, use `/v1`.

## Environment setup

Copy `.env.example` to `.env` and set at minimum:
- `OPENAI_API_KEY` — required for RAG and agent runs
- `JWT_SECRET_KEY` — secret for signing AgentTrust JWTs (default is insecure)
- `DATABASE_URL` — PostgreSQL connection string

Additional configurable env vars (with defaults):
- `OPENAI_LLM_MODEL` — `gpt-4o-mini`
- `OPENAI_EMBEDDING_MODEL` — `text-embedding-3-small`
- `OPENAI_EMBEDDING_DIMENSIONS` — `1536`
- `MAX_RETRIEVAL_CHUNKS` — `8`
- `JWT_ACCESS_TOKEN_EXPIRE_HOURS` — `8`
- `DEFAULT_ADMIN_EMAIL` — `admin@agenttrust.io`
- `DEFAULT_ADMIN_PASSWORD` — `Admin1234!`
- `API_BASE_URL` — `http://localhost:8000` (used to build OAuth2 redirect URIs)
- `FRONTEND_URL` — `http://localhost:3000`
- `APPROVAL_WEBHOOK_URL` — empty (set to receive `approval_required` / `approval_decided` POST events)
- `SMTP_HOST` / `SMTP_PORT` / `SMTP_USER` / `SMTP_PASSWORD` / `SMTP_FROM` / `SMTP_TLS` / `SMTP_STARTTLS` — optional SMTP config; leave `SMTP_HOST` empty to disable email

**LLM provider switching** (`LLM_PROVIDER` env var, default `openai`):
| Value | Packages needed | Key env vars |
|---|---|---|
| `openai` | already installed | `OPENAI_API_KEY` |
| `azure_openai` | `langchain-openai` (included) | `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_DEPLOYMENT` |
| `anthropic` | `langchain-anthropic` (uncomment in requirements.txt) | `ANTHROPIC_API_KEY` |
| `ollama` | `langchain-ollama` (uncomment in requirements.txt) | `OLLAMA_BASE_URL`, `OLLAMA_MODEL` |

On first startup, the backend auto-seeds the default tenant and admin user (`_seed_defaults` in `main.py`). Keycloak setup is no longer required.

## Architecture

AgentTrust is a multi-tenant AI trust layer. Every AI agent query flows through: **RAG retrieval → LLM generation → policy evaluation → audit log**. The LangGraph agent graph in `backend/app/agents/orchestrator.py` wires these nodes together.

### Authentication (new — Keycloak optional)

AgentTrust now issues its own JWTs (`auth/jwt_service.py`) rather than requiring Keycloak. Login flow (`api/auth.py`):

1. Try local email/password (bcrypt hash in `users` table)
2. If no local match → try configured **Auth Providers** (credential delegation or OIDC)
3. On external success → auto-provision user in DB and issue JWT

`auth/dependencies.py` → `get_current_user` decodes the JWT, then calls `auth/user_verification.py` → `verify_user`, which checks all active **Identity Providers** (Redis-cached for 5 min). Access is denied only if at least one provider is configured and all providers reject the user.

**SAML 2.0 SSO** (`api/saml.py` + `auth/saml.py`):
- `GET /v1/auth/saml/{provider_id}/login` → redirect to IdP
- `POST /v1/auth/saml/{provider_id}/acs` → validate SAMLResponse, auto-provision user, issue JWT
- `GET /v1/auth/saml/{provider_id}/metadata` → SP metadata XML for IdP registration
- Configured via an `AuthProvider` record with `provider_type="saml"` and `extra_params.metadata_url`

**Helm chart** (`helm/agenttrust/`):
- Deploys backend (2 replicas), frontend (2 replicas), PostgreSQL and Redis subcharts
- Secrets managed via `helm install --set backend.secrets.openaiApiKey=...`
- Ingress with TLS termination via cert-manager annotation
- `kubectl apply` after `helm dependency update helm/agenttrust`

**Three auth-related models in `db/models.py`:**
| Model | Purpose |
|---|---|
| `User` | Local users with bcrypt passwords and RBAC roles |
| `AuthProvider` | Credential-delegation or OIDC providers (Azure AD, Okta, SAP, etc.) |
| `AuthAdapter` | Legacy credential-delegation config (kept for backward compat) |
| `IdentityProvider` | Checks if a JWT-authenticated user is a known/active employee in an external system |

### Backend (`backend/app/`)

| Module | Purpose |
|---|---|
| `agents/orchestrator.py` | LangGraph state machine: retrieve → generate → policy_check → complete/await_approval |
| `api/agents.py` | Register AI agents with trust profiles (`allowed_tools`, `forbidden_actions`, `risk_class`, `data_scope`); `POST /{id}/run` executes them through the orchestrator |
| `api/` | FastAPI routers (auth, auth_adapters, auth_providers, identity_providers, bridge, bridge_tunnel, mcp_gateway, policy_bundle, query, connectors, documents, audit, approvals, metrics) |
| `auth/jwt_service.py` | Issues and verifies AgentTrust JWTs (HS256); bcrypt password hashing |
| `auth/oidc.py` | OIDC discovery, code exchange, role mapping for federated login |
| `auth/user_verification.py` | Checks all active IdentityProviders per request; Redis-cached |
| `policies/engine.py` | ABAC/RBAC policy evaluator; returns `ALLOW`, `DENY`, or `REQUIRE_APPROVAL` |
| `rag/` | Document ingestion (chunking + embeddings) and retrieval (pgvector similarity search) |
| `audit/service.py` | Append-only event log with SHA-256 hash chain for tamper detection |
| `connectors/` | Generic REST connector framework: `discovery.py` (OpenAPI spec parsing), `sync.py` (paginated fetch + RAG indexing) |
| `db/models.py` | SQLAlchemy models; every table has `tenant_id` for multi-tenancy |

### Frontend (`frontend/src/`)

| Path | Purpose |
|---|---|
| `app/` | Next.js App Router pages: dashboard (landing), chat, approvals, documents, audit, connectors, authentication, auth-adapters, identity-providers, tools |
| `app/authentication/` | Login page (email/password → `POST /api/auth/login`); token stored in `localStorage` as `at_token` |
| `app/oauth-callback/` | Handles OIDC redirect after external SSO login |
| `lib/api.ts` | Typed API client for all backend endpoints |
| `lib/auth.tsx` | JWT-based auth context (replaces Keycloak-js); `useAuth()` returns `{ token, userEmail, roles, tenantId, logout, ready }` |
| `lib/types.ts` | Shared TypeScript types |
| `components/` | Sidebar and shared UI components |

### MCP gateway (cloud path)

The backend exposes a hosted MCP endpoint directly at `POST /v1/mcp/{tenant_id}` (JSON-RPC 2.0) and `GET /v1/mcp/{tenant_id}/sse` (SSE keep-alive for Claude Desktop). MCP clients pointed at the hosted API use this path; every tool call passes through the policy engine before being forwarded to the bridge.

Claude Desktop config for the hosted path:
```json
{
  "mcpServers": {
    "mycompany": {
      "url": "https://api.agenttrust.io/v1/mcp/<tenant_id>",
      "headers": { "Authorization": "Bearer <at_token>" }
    }
  }
}
```

### Bridge / MCP server (`sdk/bridge/`)

A local sidecar process (port 7700) that:
- Exposes a local **MCP server** at `/mcp` for Claude Desktop and other MCP clients on the local network
- Opens an **outbound-only WebSocket** to the backend at `/v1/bridge-tunnel` — no inbound firewall rules needed; the cloud routes tool calls down to the bridge via this tunnel
- Accepts AgentTrust JWTs in the `Authorization` header, or per-employee credentials via `X-AT-Username` / `X-AT-Password` headers (the bridge exchanges these for a user-scoped JWT on each call)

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

### Running tests

```bash
cd backend
pytest                    # run all tests
pytest tests/test_policy_engine.py -v   # single file
```

Tests use SQLite in-memory — no database or Redis needed. Test files: `tests/test_policy_engine.py`, `tests/test_auth.py`, `tests/test_audit.py`.

### Database migrations (Alembic)

Alembic is wired up at `backend/migrations/` with async support. Docker startup runs `alembic upgrade head` automatically.

```bash
# After changing any SQLAlchemy model, generate a migration:
cd backend && alembic revision --autogenerate -m "describe the change"

# Apply all pending migrations manually:
cd backend && alembic upgrade head

# Roll back one migration:
cd backend && alembic downgrade -1
```

The baseline revision (`0001_baseline`) is a no-op — it marks the initial schema as already applied for existing installs.

### Key design constraints

**Multi-tenancy**: every DB query must scope to `tenant_id`. The SQLAlchemy models all carry this field; never query without it.

**Audit immutability**: `audit/service.py` builds a SHA-256 hash chain. Each event stores `previous_hash`, creating a tamper-evident log. Do not add update or delete paths to `AuditEvent`.

**RAG relevance threshold**: chunks with cosine similarity below 0.4 are excluded from policy evaluation (`rag/retrieval.py`). This prevents low-relevance sensitive chunks from blocking unrelated queries.

**Policy engine flow**: the agent orchestrator calls the policy engine only when a `planned_action` is present in the request. Read-only RAG queries skip policy evaluation and go straight to `complete`.

**Connector sync**: `connectors/sync.py` handles pagination generically (cursor, page-based, offset-based) and re-indexes records into the RAG store. Auth types supported: `api_key`, `bearer`, `basic`, `oauth2`, `jwt_login`.

**Anthropic embedding fallback**: when `LLM_PROVIDER=anthropic`, the LLM uses Claude but embeddings still route through OpenAI (Anthropic has no embedding API). `OPENAI_API_KEY` must be set even when using the Anthropic LLM provider.

**Identity provider gating**: `auth/user_verification.py` runs on every authenticated request. If zero providers are configured, all users pass. If any provider is configured and rejects the user, the request is blocked with 403. Results are Redis-cached per `(provider_id, email)` for 5 minutes; invalidated when a provider is updated or deleted.

### Infrastructure
- **Nginx** (`infrastructure/nginx/`) — reverse proxy; routes `/api` to FastAPI, everything else to Next.js
- **Keycloak** (`infrastructure/keycloak/`) — optional SSO; realm `agenttrust` with roles: `admin`, `support_agent`, `finance_controller`; no longer required for the core auth flow
- **PostgreSQL + pgvector** — single database for all data including vector embeddings
- **Redis** — session, policy, and identity-provider result caching
- **Demo ERP** (`demo-erp/`) — mock FastAPI service (invoices, employees, customers, purchase orders, inventory, payroll) used to demonstrate bridge connector tool discovery
