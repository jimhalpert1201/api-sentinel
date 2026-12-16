# 🛡️ API Sentinel

[![CI Pipeline](https://github.com/jimhalpert1201/api-sentinel/actions/workflows/ci.yml/badge.svg?branch=develop)](https://github.com/jimhalpert1201/api-sentinel/actions/workflows/ci.yml?query=branch%3Adevelop)
[![Version](https://img.shields.io/badge/version-v1.0.0-emerald.svg)](https://github.com/jimhalpert1201/api-sentinel/releases)
[![Python](https://img.shields.io/badge/python-3.13-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.163-009688.svg)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/react-18-61dafb.svg)](https://react.dev/)
[![TypeScript](https://img.shields.io/badge/typescript-5.6-3178c6.svg)](https://www.typescriptlang.org/)
<!-- AUTO-TESTS-BADGE:START -->
[![Tests](https://img.shields.io/badge/tests-180%20backend%20%2B%206%20frontend-success.svg)](https://github.com/jimhalpert1201/api-sentinel/actions/workflows/ci.yml)
<!-- AUTO-TESTS-BADGE:END -->
[![License](https://img.shields.io/badge/license-MIT-purple.svg)](LICENSE)

**API Sentinel** is an enterprise-grade, zero-cost full-stack API monitoring, telemetry, and incident observability platform. Monitor target endpoints, capture sub-millisecond latency percentiles, automate outage detection, dispatch durable webhook notifications, and triage incidents through an Emil Kowalski-inspired dark observability dashboard.

---

## 🌟 Key Capabilities

- **Automated Health Probes (Local & Distributed):** Supports both a native `asyncio` **ARQ + Redis** distributed worker (`SCHEDULER_MODE=worker`, with leader-locked scheduling and per-monitor execution locks) and a zero-broker in-process async scheduler (`SCHEDULER_MODE=in_process`) for local development.
- **Deep Latency Analytics:** Sliding time-window metrics (`24h`, `7d`, `30d`) computing average latency, `p50`, `p95`, `p99` percentiles, and continuous time-series chart data with `LATENCY | UPTIME %` views.
- **Incident Lifecycle Engine:** Automated incident generation after $N$ consecutive check failures, automated resolution upon recovery, audit timeline logging, and in-place operator acknowledgment.
- **Durable Outbound Webhooks:** Transactional `WebhookOutbox` persistence inside the incident database transaction with SSRF protection (blocking loopback, RFC1918, link-local metadata, and unsafe redirects), worker delivery, and exponential backoff retries.
- **Observability Web Dashboard:** Built with React 18, TypeScript, Vite, TanStack Query, and Tailwind CSS. Features persistent dark sidebar AppShell (`#0e1526`), real-time Fleet Health Dot Matrix, Server-Sent Events (`/api/v1/stream/events`) with configurable polling & stale/offline connection status, guided 3-step monitor modal, and expandable diagnostic probe inspector.
- **Micro-Interaction Craft:** Emil Kowalski design engineering principles with [Sonner](https://sonner.emilkowal.ski/) toast notifications, tactile spring physics (`active:scale-[0.97]`), glass rim-lighting (`surface-card`), and stable tabular typography (`tabular-nums`).
- **Resilient Multi-Tenant Auth:** Single-in-flight token refresh mutex with subscriber queuing preventing token family reuse lockouts, password complexity validation, startup JWT secret enforcement, and Redis-backed / in-memory sliding-window rate limiting (`429`).
- **Platform Observability & Reliability:** Exposes Kubernetes-style liveness/readiness probes (`/health/live`, `/health/ready`), Prometheus `/metrics`, optional OpenTelemetry tracing (`OTEL_EXPORTER_OTLP_ENDPOINT`), structured JSON logs with `X-Request-ID` correlation, PostgreSQL `percentile_cont` aggregations, and automated check retention pruning (`CHECK_RETENTION_DAYS=90`).
- **Production Packaging:** 5-service Docker Compose stack (**PostgreSQL 16**, **Redis 7**, **FastAPI**, **ARQ Worker**, **Nginx SPA**) plus an optional `observability` profile (**Prometheus**, **Loki**, **Promtail**, **Grafana**), non-root container user (`sentinel`), and reproducible `requirements.lock`.

---

## 🛠️ Tech Stack

| Layer | Technologies & Architecture |
|---|---|
| **Frontend UI** | React 18, TypeScript, TanStack Query, Vite, Tailwind CSS, Recharts, Lucide Icons, Sonner |
| **Backend API** | Python 3.13, FastAPI 0.163, Pydantic v2, Uvicorn |
| **Workers & Queue** | ARQ 0.28 + Redis 7 (distributed worker mode) / In-Process Asyncio Scheduler (local dev) |
| **ORM & Storage** | SQLAlchemy 2.1, Alembic Migrations, PostgreSQL 16 (`psycopg 3`) / SQLite WAL mode |
| **Security & Auth** | JWT Access & Refresh Token Rotation, BCrypt (cost $\ge 12$), RBAC, SSRF Guard, Redis Rate Limiter |
| **Container & Ops** | Docker, Multi-Stage Builds, Nginx Reverse Proxy, Docker Compose, Prometheus, Grafana, Loki |
| **Quality & CI/CD** | Pytest, Vitest, ESLint, Ruff, GitHub Actions (Backend, Frontend, Postgres+Redis Integration), Dependabot |

---

## 🚀 Quick Start Guide

You can run API Sentinel using any of the 3 supported modes:

### Mode 1: Docker Compose (Recommended — Full Distributed Stack)

Launch the full 5-container fleet (**PostgreSQL 16** + **Redis 7** + **FastAPI Backend** + **ARQ Worker** + **Nginx Frontend**) with a single command:

```bash
# 1. Clone repository
git clone https://github.com/jimhalpert1201/api-sentinel.git
cd api-sentinel

# 2. Optional: seed sample admin/developer test accounts on first boot
SEED_SAMPLE_USERS=true docker compose up --build -d
```

*(Note: `SEED_SAMPLE_USERS` defaults to `false` for safety; pass `SEED_SAMPLE_USERS=true` when booting a demo/test environment.)*

- **Web Dashboard**: [http://localhost:3000](http://localhost:3000) (override via `FRONTEND_PORT`)
- **API Health, Readiness & Metrics**: [http://localhost:8000/health/ready](http://localhost:8000/health/ready) | [http://localhost:8000/health/live](http://localhost:8000/health/live) | [http://localhost:8000/metrics](http://localhost:8000/metrics) (override via `BACKEND_PORT`)
- **Interactive Swagger Docs**: [http://localhost:8000/docs](http://localhost:8000/docs)
- **ReDoc Documentation**: [http://localhost:8000/redoc](http://localhost:8000/redoc)

Optional **Observability Stack** (**Prometheus**, **Loki**, **Promtail**, provisioned **Grafana**):

```bash
SEED_SAMPLE_USERS=true docker compose --profile observability up --build -d
```

- **Grafana Dashboard**: [http://localhost:3002](http://localhost:3002) (override via `GRAFANA_PORT`, default login `admin` / `sentinel_grafana`)
- **Prometheus UI**: [http://localhost:9090](http://localhost:9090) (override via `PROMETHEUS_PORT`)

---

### Mode 2: One-Click Windows Launcher (`run.bat`)

For Windows workstations with Python and Node.js installed (zero external Redis/Postgres required — uses SQLite WAL + in-process scheduler):

```powershell
.\run.bat
```

*The launcher automatically applies Alembic migrations, installs frontend packages on first run, starts the Vite development server in the background, launches FastAPI with hot reload, and opens your browser to `http://localhost:5173`.*

---

### Mode 3: Manual Local Development

#### 1. Backend Server
```bash
cd backend
python -m venv venv
.\venv\Scripts\activate          # Windows
# source venv/bin/activate       # macOS / Linux

pip install -r requirements.lock
alembic upgrade head
python scripts/seed_users.py     # Initialize sample admin & user accounts
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

#### 2. Frontend Development Server
```bash
cd frontend
npm install
npm run dev
```

*(To override the Vite `/api` proxy port locally without editing tracked files, set `VITE_API_PROXY_TARGET=http://127.0.0.1:8001` in a gitignored `frontend/.env.local`.)*

Visit the dashboard at [http://localhost:5173](http://localhost:5173).

### Database & Worker Modes

- **Local Development (`run.bat` / Manual):** Defaults to **SQLite** (`sqlite:///./sentinel.db`) with `PRAGMA foreign_keys=ON`, `journal_mode=WAL`, and `busy_timeout=5000`, `SCHEDULER_MODE=in_process`, and `RATE_LIMIT_BACKEND=memory`.
- **Docker Compose / Distributed Deployment:** Defaults to **PostgreSQL 16** (`psycopg[binary]==3.3.10`) + **Redis 7**, `SCHEDULER_MODE=worker` (dedicated `arq app.workers.arq_worker.WorkerSettings` container), and `RATE_LIMIT_BACKEND=redis`.

See [docs/decisions/](docs/decisions/README.md) for Architecture Decision Records (ADRs).

---

## 🔑 Pre-Seeded Test Accounts

When `SEED_SAMPLE_USERS=true` is set (or after running `python backend/scripts/seed_users.py`), the following credentials are ready for testing:

| Role | Username | Email | Default Password | Permissions |
|---|---|---|---|---|
| **Admin** | `admin` | `admin@apisentinel.dev` | `AdminPassword123!` | System-wide observability, all monitors & users |
| **User** | `developer` | `developer@apisentinel.dev` | `UserPassword123!` | Standard tenant: CRUD own monitors & incidents |

---

## 📊 Features & Phase Traceability

- [x] **Core Platform (Phases 1–6):** SQLAlchemy 2.1 ORM models, Alembic migrations, JWT access/refresh rotation, RBAC, automated probes, incident lifecycle, latency percentiles, React 18 dashboard, and Docker/CI packaging.
- [x] **Hardening & Phase 0 Foundation:** SSRF guard, startup JWT secret enforcement, locked `requirements.lock`, ESLint + Vitest gates, SQLite WAL enforcement, `v1.0.0` version parity, and ADRs (`docs/decisions/`).
- [x] **Roadmap Phase 1 (Distributed Backend):** PostgreSQL 16 + Redis 7 in Docker Compose, native-async ARQ worker + leader-locked cron scheduling, transactional `WebhookOutbox` with exponential backoff, Redis sliding-window rate limiter, and CI Postgres+Redis integration tests.
- [x] **Roadmap Phase 2 (Observability & Reliability):** `/health/live`, `/health/ready`, Prometheus `/metrics`, OpenTelemetry tracing hooks, structured JSON logs with `X-Request-ID`, SQL `percentile_cont` aggregations, `check_results` retention pruning, Grafana/Loki/Prometheus Compose profile, and Locust load-testing harness.
- [x] **Roadmap Phase 3 (Dashboard Data Freshness):** TanStack Query caching & invalidation, configurable polling presets (`10s`/`15s`/`30s`/`Paused`), authenticated SSE stream (`/api/v1/stream/events`) with Nginx buffering disabled, live freshness/reconnect UI status pill, and offline/stale recovery tests.

---

## 🧪 Testing & Quality Gates

Run backend unit and integration test suite:
```bash
cd backend
.\venv\Scripts\pytest --cov=app --cov-report=term-missing tests/
```
<!-- AUTO-METRICS:START -->
```text
Backend:  180 passed, 1 skipped (live Postgres+Redis test runs in CI) | 91% coverage | Ruff: 0 errors
Frontend: 6 passed (Vitest) | ESLint: 0 errors | tsc --noEmit & vite build: pass
```
<!-- AUTO-METRICS:END -->

Run frontend lint, typecheck, unit tests, and production build:
```bash
cd frontend
npm run lint
npm run typecheck
npm test
npm run build
```

---

## 📂 Project Directory Structure

```text
api-sentinel/
├── backend/                      # FastAPI Python Application
│   ├── alembic/                  # Database migration versions
│   ├── app/
│   │   ├── api/v1/endpoints/     # REST & SSE routes (auth, users, monitors, incidents, stream)
│   │   ├── auth/                 # JWT tokens, password hashing, dependencies
│   │   ├── core/                 # Config, DB engine, health, logging, telemetry, SSRF, rate limiter
│   │   ├── models/               # SQLAlchemy ORM entity models (incl. WebhookOutbox)
│   │   ├── schemas/              # Pydantic v2 request/response contracts
│   │   ├── services/             # Health checker, incident detector, metrics, webhooks
│   │   └── workers/              # In-process scheduler & ARQ distributed worker
│   ├── scripts/                  # User seeding script (seed_users.py)
│   ├── tests/                    # Backend pytest unit & integration suites
│   ├── Dockerfile                # Python 3.13-slim container
│   ├── entrypoint.sh             # Auto-migration, secret init & service entrypoint
│   ├── requirements.txt          # Pinned direct dependencies
│   └── requirements.lock         # Cross-platform locked dependencies
├── frontend/                     # React 18 + Vite Web Dashboard
│   ├── src/
│   │   ├── __tests__/            # Vitest component & contract tests
│   │   ├── api/                  # Axios client with refresh mutex & endpoints
│   │   ├── components/           # AppShell, MonitorCard, Modal, Charts, Sonner
│   │   ├── context/              # AuthContext & TelemetryContext (freshness/SSE) providers
│   │   ├── hooks/                # TanStack Query hooks for monitors, metrics & incidents
│   │   ├── lib/                  # Shared QueryClient & hierarchical query keys
│   │   ├── pages/                # Login, Register, Dashboard, Details, Incidents
│   │   └── types/                # TypeScript interfaces
│   ├── Dockerfile                # Multi-stage build (Node 20 -> Nginx)
│   ├── eslint.config.js          # ESLint flat config
│   ├── nginx.conf                # SPA routing, security headers & /api/ reverse proxy
│   └── vitest.config.ts          # Vitest jsdom test config
├── docs/                         # Requirements, architecture, ADRs, plans & DevOps audits
│   ├── decisions/                # Architecture Decision Records (ADRs)
│   ├── devops/                   # Pre-commit safety checklists & scope checkers
│   └── superpowers/plans/        # Phase implementation plans
├── infrastructure/               # Observability stack configs (Prometheus, Loki, Grafana)
├── tests/load/                   # Isolated Locust load-test suite & setup guide
├── .agents/skills/               # Workspace agent skills (pre-commit & PR prep)
├── .github/
│   ├── scripts/                  # CI automation helpers (README metrics sync)
│   ├── workflows/                # CI pipeline & develop README sync workflow
│   └── dependabot.yml            # Weekly pip, npm & GitHub Actions updates
├── SECURITY.md                   # Vulnerability reporting policy
├── docker-compose.yml            # 5-service stack (Postgres, Redis, API, ARQ Worker, Nginx)
└── run.bat                       # One-click Windows local development launcher
```

---

## 📄 License

This project is licensed under the MIT License — see the [LICENSE](LICENSE) file for details.
