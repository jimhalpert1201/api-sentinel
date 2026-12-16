# ADR 0001: SQLite WAL Default for v1.0 & PostgreSQL Deployment Path

- **Status:** Accepted
- **Date:** 2026-12-16

## Context

API Sentinel targets zero-cost local development and single-node Docker Compose operation in v1.0 while keeping an upgrade path to multi-worker production deployments.

## Decision

1. **Default local/single-container engine:** Use SQLite (`sqlite:///./sentinel.db` locally; `sqlite:////app/data/sentinel.db` in Docker) with `PRAGMA foreign_keys=ON`, `PRAGMA journal_mode=WAL`, and `PRAGMA busy_timeout=5000` enforced on file-backed connections in `backend/app/core/database.py`.
2. **Dialect-agnostic ORM & migrations:** Use SQLAlchemy 2.x models and Alembic migrations without SQLite-only query assumptions, and configure connection pooling (`pool_pre_ping=True`, `pool_size=10`, `max_overflow=20`) when `DATABASE_URL` is non-SQLite.
3. **Production upgrade path (Phase 1):** Add a PostgreSQL service and PostgreSQL DBAPI driver (`psycopg[binary]`) when moving to multi-worker / distributed workers.

## Consequences

- **Positive:** Zero external database setup for `run.bat`, `pytest` (`sqlite:///:memory:`), and single-node `docker compose up`.
- **Negative / Limits:** SQLite allows only one writer at a time and cannot be shared across horizontally scaled containers; migrating to PostgreSQL is required before scaling API replicas or external workers.
