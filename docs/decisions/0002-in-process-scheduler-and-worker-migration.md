# ADR 0002: In-Process Async Scheduler for v1.0 & Dedicated Worker Path

- **Status:** Accepted
- **Date:** 2026-12-16

## Context

Health probes (`httpx.AsyncClient`) and webhook notifications need periodic and background execution. Early versions prioritized single-command local execution (`run.bat` and single-backend `docker compose`) without requiring external brokers.

## Decision

1. **v1.0 mechanism:** Run `AsyncMonitorScheduler` inside FastAPI's `lifespan` (`backend/app/workers/scheduler.py`), bounding probe concurrency with `asyncio.Semaphore(10)` and opening isolated DB sessions per check. Dispatch incident webhooks asynchronously via `asyncio.create_task` (`backend/app/services/webhook_service.py`).
2. **Phase 1 target:** Decouple scheduling and execution from FastAPI into Redis + a dedicated background worker/scheduler (e.g., Celery + Beat or native-async ARQ) paired with a transactional webhook outbox table.

## Consequences

- **Positive:** Minimal operational footprint for v1.0; zero broker dependencies to run locally.
- **Negative / Limits:** Running multiple Uvicorn workers (`--workers > 1`) or multiple API replicas will start duplicate schedulers, and in-flight webhook tasks can be lost on process termination until the Phase 1 outbox + worker migration lands.
