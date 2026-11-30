claude --resume cc317c17-bf4a-43df-8e1b-7f59a00cc26b

# AgentTrust

**Universal AI Action Trust Layer for Enterprises**

AgentTrust is a multi-tenant SaaS platform that sits between employees, AI agents, and enterprise systems. It enforces identity, permissions, and business policies at every step — so AI can retrieve and recommend, but only act within clearly defined boundaries.

---

## What it does

- **Permission-aware RAG** — retrieves only documents the authenticated user is authorized to see, filtered by role and sensitivity level
- **Policy engine** — role-aware, attribute-based rules decide whether a request is allowed, requires approval, or is denied
- **Human-in-the-loop approvals** — high-risk actions are routed to the right approver; employees track their own requests in "My Requests"
- **Immutable audit log** — every query, policy decision, and approval is recorded with a full evidence trail
- **Document lifecycle management** — upload, sensitivity update, and delete are gated by role and hierarchical ownership

---

## Stack

| Layer | Technology |
|---|---|
| Frontend | Next.js 14, TypeScript, Tailwind CSS |
| Backend | FastAPI, Python |
| Auth | Keycloak (SSO, RBAC, multi-tenant) |
| Database | PostgreSQL + pgvector |
| AI | OpenAI (GPT-4o-mini + text-embedding-3-small) |
| Infrastructure | Docker Compose, Nginx |

---

## Getting started

### Prerequisites

- Docker Desktop
- An OpenAI API key

### 1. Clone and configure

```bash
git clone https://github.com/Avikheni35/AgentTrust.git
cd AgentTrust
cp .env.example .env
# Edit .env and set OPENAI_API_KEY
```

### 2. Start the stack

```bash
docker compose up --build
```

### 3. Seed Keycloak

Wait for Keycloak to be ready, then run:

```bash
docker compose exec keycloak python /opt/keycloak/setup.py
```

### 4. Open the app

| Service | URL |
|---|---|
| App | http://localhost:3000 |
| Keycloak admin | http://localhost:8080 |
| API docs | http://localhost:8000/docs |

---

## Default users

| Email | Password | Role |
|---|---|---|
| admin@agenttrust.dev | admin | admin |
| support@agenttrust.dev | support | support_agent |
| finance@agenttrust.dev | finance | finance_controller |

---

## Project structure

```
├── backend/
│   ├── app/
│   │   ├── api/          # REST endpoints (query, documents, approvals, audit)
│   │   ├── auth/         # Keycloak JWT validation
│   │   ├── policies/     # Policy engine
│   │   ├── rag/          # Document ingestion and retrieval
│   │   └── audit/        # Immutable audit service
│   └── requirements.txt
├── frontend/
│   └── src/
│       ├── app/          # Next.js pages (chat, approvals, documents, audit)
│       ├── components/   # Sidebar, shared UI
│       └── lib/          # API client, auth context, types
├── infrastructure/
│   ├── keycloak/         # Realm + user seed script
│   ├── nginx/            # Reverse proxy config
│   └── postgres/         # DB init + policy seed SQL
└── docker-compose.yml
```

---

## Key features

### Role-aware policies

Policies evaluate both the user's role and the document sensitivity level together. A `support_agent` accessing a `confidential` document triggers a `finance_controller` approval request; an admin accessing the same document is allowed through directly.

### Relevance threshold

RAG chunks with similarity below 0.4 are excluded from policy evaluation. This prevents low-relevance chunks from a sensitive document from incorrectly blocking a general knowledge question.

### Approval workflow

```
Employee asks question
    → Policy engine: REQUIRE_APPROVAL
    → Approval task created (pending)
    → Approver sees it in Approvals inbox
    → Approver approves / rejects
    → Employee sees result in My Requests
    → Employee clicks "Go to chat" → question auto-submitted
```

### Document ownership

Admins can modify any document. All other roles can only modify documents they uploaded themselves.

---

## License

MIT
