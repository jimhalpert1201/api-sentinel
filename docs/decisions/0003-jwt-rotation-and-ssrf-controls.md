# ADR 0003: Refresh Token Rotation, Startup Secret Guard & Outbound SSRF Controls

- **Status:** Accepted
- **Date:** 2026-12-16

## Context

API Sentinel handles multi-tenant authentication and performs server-initiated outbound HTTP requests (health probes and incident webhooks) to user-configured URLs.

## Decision

1. **JWT rotation & reuse detection:** Store hashed refresh tokens (`jti`) in `refresh_tokens`, rotate on every `/api/v1/auth/refresh`, and revoke the session family on token reuse.
2. **Fail-fast secret guard:** `Settings.validate_security_settings()` refuses startup when `DEBUG=false` and `JWT_SECRET_KEY` is shorter than 32 characters or matches known placeholder values. Docker `entrypoint.sh` generates and persists a random 48-byte secret at `/app/data/.jwt_secret` if none is supplied.
3. **SSRF protection:** `backend/app/core/network.py` validates schemes (`http`/`https`), blocks private/loopback/link-local/reserved IP ranges (including IPv4-mapped IPv6 and DNS resolution results), and disables automatic redirect following in favor of hop-by-hop validation unless `ALLOW_PRIVATE_TARGETS=true` is explicitly set.

## Consequences

- **Positive:** Prevents token replay, eliminates accidental production boots with default repo secrets, and blocks internal network/cloud-metadata probing by default.
- **Negative / Limits:** Local targets (`localhost`, `127.0.0.1`, RFC1918) require setting `ALLOW_PRIVATE_TARGETS=true` explicitly in development environments. Rate limiting (`backend/app/core/rate_limiter.py`) remains single-process in-memory until Redis is introduced in Phase 1.
