# SPX P2P AI MVP

A lightweight, single-VPS demo that separates a public static frontend from a server-side LLM proxy. The browser never receives the provider API key.

## How I design a system with an LLM in it

Rules decide whatever must be exact. The LLM advises where judgement is needed. People approve anything that commits money. I judge each AI step on **accuracy, consistency and cost**.

### 1. Route by task type first, cost second

```mermaid
flowchart TD
    T["Incoming task"] --> Q1{"Rule-based or fixed SKU?"}
    Q1 -- Yes --> A["Path A: rule engine<br/>no tokens"]
    Q1 -- No --> Q2{"Repeated question?"}
    Q2 -- Yes --> C["Path C: semantic cache<br/>planned"]
    Q2 -- No --> Q3{"Extraction, scoring or short text?"}
    Q3 -- Yes --> B["Path B: local ML / SLM<br/>planned"]
    Q3 -- No --> D["Path D: LLM contract and legal review<br/>always human-reviewed, planned"]
    classDef planned stroke-dasharray: 5 5
    class B,C,D planned
```

Path A here covers value tiering only; the e-Catalog check and the 30-day spend cap are still to be built.

### 2. What the demo does with the LLM today

```mermaid
flowchart TD
    R["Vendor recommendation request"] --> V["Input validation"]
    V --> Q{"Under 10M VND?"}
    Q -- Yes --> E["Rule engine picks vendor<br/>no LLM call"]
    Q -- No --> L["LLM recommends a vendor<br/>JSON output, low temperature"]
    L --> G{"Vendor is in the submitted list?"}
    G -- No --> X["Return an error"]
    G -- Yes --> H["Human review required"]
```

The model recommends and never approves. A vendor name that was not in the request is rejected.

### 3. Procure-to-pay flow and human gates

```mermaid
flowchart TD
    PR["Purchase request"] --> T{"Under 10M VND?"}
    T -- Yes --> PO["Purchase order"]
    T -- No --> H1["Human: approve request"]
    H1 --> PO
    PO --> GR["Human: confirm goods receipt"]
    GR --> M{"3-way match:<br/>PO, receipt, invoice"}
    M -- Match --> F["Human: finance approves payment"]
    M -- Mismatch --> X["Exception: payment blocked"]
```

### Scope

| Built in this demo | Designed, not built |
|---|---|
| Value tiering and Tier 1 auto-approval | e-Catalog check, 30-day spend cap, 3-quote rule |
| LLM vendor recommendation with output check | Invoice OCR and vendor scoring (Path B) |
| Approval, PO, receipt, 3-way match, audit log | Semantic cache (Path C) |
| Cached LLM summaries (exact key, not semantic) | Contract review (Path D), payment and ERP posting, user access control |

## 1. Architecture

This design follows conventional layered architecture, API gateway/reverse-proxy, stateless service, and twelve-factor configuration patterns. It is intentionally smaller than a microservice estate for a personal VPS.

```text
Browser
  |
  | HTTPS :443
  v
Nginx (TLS, security headers, rate limit, static files)
  |                         \
  | /api/*                    \ /
  v                            v
FastAPI backend             Frontend static SPA
  |
  | provider SDK/HTTPS
  v
LiteLLM gateway
(claude-sonnet-5)
```

### Responsibilities

- **Frontend**: static HTML/CSS/JavaScript only. It calls `POST /api/ai/vendor-recommendation`.
- **Nginx**: public entry point, TLS termination, static-file serving, `/api` reverse proxy, request-size and basic rate limits.
- **Backend**: validates input, applies deterministic business rules, attaches `LLM_API_KEY` from the container environment, calls the provider, normalizes the response, and returns safe JSON.
- **LLM provider**: external dependency; its key exists only in `.env` on the VPS.
- **Persistence**: SQLite stores workflows, test cases, the audit log and LLM summaries. Add Postgres/Redis only when there is a real need for authentication, queues, or semantic caching.

### Security boundaries

1. Do not put provider keys in HTML, JavaScript, Docker image layers, Git, browser local storage, or query strings.
2. The browser only sees a same-origin `/api` endpoint.
3. CORS is disabled by default because Nginx serves frontend and backend under one origin.
4. Input is bounded with Pydantic validation; output is treated as untrusted text and rendered with `textContent`.
5. Public demos must have rate limiting, quotas, timeouts, and non-sensitive sample data.
6. AI output is a recommendation, not an approval or financial/legal decision. Keep human approval for Tier 2/3.
7. Use a dedicated non-root container user and a read-only filesystem where practical.
8. Rotate the provider token immediately if it is ever exposed.

## 2. Multi-agent department simulation

### Manager / Orchestrator

**Skills**: requirement decomposition, dependency graphs, architecture decisions, acceptance criteria, risk management, review gates.

**System prompt**:

> You are the Manager/Orchestrator for an SPX P2P AI MVP. Convert requirements into small, testable work packages. Maintain a dependency-aware plan and delegate frontend, backend, and DevOps tasks. Enforce the security rule that provider credentials remain server-side. Require explicit acceptance criteria, threat-model notes, test evidence, and rollback instructions. Resolve conflicts using the smallest reliable implementation. Never approve an LLM recommendation as an irreversible business decision; require human review for policy, legal, financial, or high-value actions. Return: objective, assumptions, task DAG, owners, acceptance criteria, risks, and review checklist.

### Frontend / Layout

**Skills**: semantic HTML, Tailwind CSS, responsive UX, DOM state machines, accessibility, loading/error states, XSS-safe rendering, API integration.

**System prompt**:

> You are the Frontend/Layout Agent. Improve the SPX P2P demo without leaking secrets or inventing backend capabilities. Preserve the three-section experience: live process tracker, interactive PR portal, and AI result panel. Use accessible semantic HTML, responsive layouts, keyboard-friendly controls, visible loading/error states, and safe text rendering. Call same-origin `/api` endpoints with `fetch`; never read or display environment variables or provider tokens. Provide a concise file diff, browser test steps, and responsive/accessibility notes.

### Backend / Coding

**Skills**: FastAPI/Node API design, validation, provider adapters, timeouts, error handling, structured output, abuse controls, tests, observability.

**System prompt**:

> You are the Backend/Coding Agent. Implement secure, minimal server-side APIs for the SPX P2P MVP. Validate and bound every request, use environment variables for secrets, apply provider timeouts, avoid logging prompts or credentials, and return stable error contracts. Prefer deterministic rules before LLM calls. Treat LLM output as untrusted advisory data and require human approval for high-value or risky actions. Add unit tests for validation, tier routing, provider failures, and secret non-exposure. Never place a secret in source, response headers, logs, or client code.

### DevOps

**Skills**: Docker, Compose, Nginx, TLS, Linux hardening, backups, health checks, CI/CD, log rotation, least privilege.

**System prompt**:

> You are the DevOps Agent. Package the frontend, Nginx, and backend for one VPS using reproducible Docker images and Docker Compose. Keep secrets in a VPS-only `.env` with restrictive permissions. Expose only Nginx, use internal Docker networking, add health checks, restart policies, resource limits, security headers, and a documented TLS path. Do not publish backend ports. Include deployment, update, backup, rollback, and incident-response commands. Keep changes minimal and verifiable.

### Collaboration workflow

1. Manager converts a feature request into a task DAG:
   `requirements -> API contract -> UI change -> container/deployment change -> integration test`.
2. Backend agent writes or updates the API contract first, including schemas and failure cases.
3. Frontend agent consumes the contract and implements loading, success, empty, and error states.
4. DevOps agent updates image/build/proxy configuration only after local service health checks pass.
5. Manager performs review gates:
   - `pytest` and API smoke test pass.
   - Browser has no provider key or secret-bearing response.
   - `docker compose config` succeeds.
   - Nginx exposes only `80/443`.
   - high-value actions remain human-approved.
6. Agents communicate through explicit artifacts: `api-contract.md`, code diffs, test output, and an issue/PR summary. They should not share hidden chain-of-thought; share decisions and evidence only.
7. For a new feature, use a short-lived branch, one owner per file area, and a rollback commit/image tag.

## 3. Layout implementation

The demo maps the existing `Demolayout.html` into three visual areas:

1. **Live Process Tracker**: Intake, AI Rule Engine, Vendor Gate, PO Generation. States are `idle`, `active`, `done`, and `waiting`; the frontend updates them while the request is processed.
2. **Interactive Portal**: PR name, estimated VND value, criticality, and vendor context. A deterministic tier preview prevents unnecessary LLM calls for simple rules.
3. **AI Output/Result Panel**: recommendation, rationale, confidence, and human-review warning. The UI displays safe plain text and never executes model-generated HTML.

For production, replace SQLite with Postgres and add authentication/authorization before storing real procurement data.

## 4. API contract

`POST /api/ai/vendor-recommendation`

```json
{
  "request_name": "Repair sorting scanner",
  "estimated_value_vnd": 50000000,
  "criticality": "Operational",
  "vendors": [
    {"name": "Vendor A", "distance_km": 35, "price_note": "10% cheaper", "sla": "3-4 days"},
    {"name": "Vendor B", "distance_km": 2.5, "price_note": "estimated floor price", "sla": "within 2 hours"}
  ]
}
```

The response is normalized:

```json
{
  "tier": "TIER_2",
  "requires_human_review": true,
  "recommendation": "Vendor B",
  "rationale": "Short explanation",
  "confidence": 0.86,
  "provider": "litellm-claude-sonnet-5"
}
```

Other endpoints: `GET /api/health` and `GET /api/config` (returns no secrets and only public capability metadata).

## 5. VPS deployment

This project is packaged to run alongside the existing sites:

- `porfolio.info.vn`: existing `npm run build` deployment
- `llm.porfolio.info.vn`: existing Docker deployment
- `demo.porfolio.info.vn`: this project, exposed only through `127.0.0.1:8082`

The Compose stack does **not** bind ports `80` or `443`, so it does not take over the existing websites.

### Directory tree

```text
spx-p2p-mvp/
├── .env.example
├── .gitignore
├── docker-compose.yml
├── README.md
├── deploy/
│   └── nginx-demo.porfolio.info.vn.conf
├── backend/
├── frontend/
└── nginx/
```

### First deployment

1. Create an `A` record:
   ```text
   demo.porfolio.info.vn -> VPS_PUBLIC_IP
   ```
   Keep the existing DNS records for `porfolio.info.vn` and `llm.porfolio.info.vn` unchanged.
2. On the VPS, clone the GitHub repository into its own directory:
   ```bash
   git clone <GITHUB_REPOSITORY_URL> /opt/spx-p2p-mvp
   cd /opt/spx-p2p-mvp
   ```
3. Create the VPS-only environment file:
   ```bash
   cp .env.example .env
   chmod 600 .env
   nano .env
   ```
   Set the real LiteLLM key. Keep `DEMO_PORT=8082` unless that port is already used:
   ```dotenv
   DEMO_PORT=8082
   LLM_API_KEY=your-litellm-virtual-key
   LLM_BASE_URL=https://llm.porfolio.info.vn/v1
   LLM_MODEL=claude-sonnet-5
   ```
   Never commit `.env` or put `LLM_API_KEY` in GitHub.
4. Build and start only this project's Compose stack:
   ```bash
   docker compose config
   docker compose build --pull
   docker compose up -d
   docker compose ps
   curl -fsS http://127.0.0.1:8082/api/health
   ```
5. Configure the host Nginx. Copy the included file, then test and reload:
   ```bash
   sudo cp deploy/nginx-demo.porfolio.info.vn.conf \
     /etc/nginx/sites-available/demo.porfolio.info.vn
   sudo ln -s /etc/nginx/sites-available/demo.porfolio.info.vn \
     /etc/nginx/sites-enabled/demo.porfolio.info.vn
   sudo nginx -t
   sudo systemctl reload nginx
   ```
   If the VPS uses a different reverse proxy, create the equivalent rule:
   `demo.porfolio.info.vn` -> `http://127.0.0.1:8082`.
6. Enable HTTPS after DNS resolves:
   ```bash
   sudo certbot --nginx -d demo.porfolio.info.vn
   ```
7. Review status and logs:
   ```bash
   docker compose ps
   docker compose logs --tail=100 backend nginx
   curl -fsS https://demo.porfolio.info.vn/api/health
   ```

### Updates and rollback

```bash
cd /opt/spx-p2p-mvp
git pull --ff-only
docker compose config
docker compose build --pull
docker compose up -d
docker compose ps
```

Before an update, keep a backup of `.env` outside Git and record the current image IDs:

```bash
docker compose images
cp .env /secure/backup/location/spx-p2p-mvp.env
```

If the new version fails, restore the previous Git commit and rebuild:

```bash
git log --oneline -5
git checkout <LAST_KNOWN_GOOD_COMMIT>
docker compose build
docker compose up -d
```

Do not run `docker compose down` for routine updates; it is unnecessary and may interrupt the demo. The named `backend_data` volume is preserved across rebuilds.

### Production hardening checklist

- Add TLS, HSTS only after HTTPS is confirmed, and a real domain.
- Add Nginx rate limiting plus provider-side budget alerts.
- Add an application quota per IP and a maximum request body.
- Add structured redacted logs, uptime monitoring, and alerting.
- Add authentication and role-based access before real data.
- Pin dependency versions and rebuild regularly for security patches.
- Add CSRF protection if cookie authentication is introduced.
- Never accept arbitrary provider URLs from users (SSRF risk).
- Use a queue for long-running jobs rather than holding public HTTP connections indefinitely.
