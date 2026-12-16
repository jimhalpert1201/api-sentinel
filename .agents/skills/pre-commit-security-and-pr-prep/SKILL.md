---
name: pre-commit-security-and-pr-prep
description: >-
  Use this skill whenever the user asks for a pre-commit audit, pre-push safety check,
  or GitHub Pull Request description in API Sentinel. Audits git staging and branch
  history for secret leaks (.env, keys, DB files), checks for accidental config or
  local port overrides, verifies backend/frontend quality gates, and generates a
  copy-pasteable GitHub Pull Request description.
---

# Pre-Commit Security, Quality & PR Preparation Runbook

Use this 4-phase verification protocol before committing, pushing, or opening a Pull Request in **API Sentinel** to prevent credential leakage, block stray local dev overrides, verify quality gates, and generate a clean GitHub PR description.

---

## 🔍 The 4-Phase Pre-Commit Verification Protocol

```text
┌─────────────────────────────────────────────┐
│ Phase 1: Sensitive File & Secret Audit      │
└──────────────────────┬──────────────────────┘
                       ▼
┌─────────────────────────────────────────────┐
│ Phase 2: Config, Lockfile & Local Override  │
└──────────────────────┬──────────────────────┘
                       ▼
┌─────────────────────────────────────────────┐
│ Phase 3: Quality Gates & Scope Isolation    │
└──────────────────────┬──────────────────────┘
                       ▼
┌─────────────────────────────────────────────┐
│ Phase 4: Structured PR Description Output   │
└─────────────────────────────────────────────┘
```

---

## Phase 1: Sensitive File & Secrets Screening

Inspect the working tree, staged changes, and branch commits against forbidden patterns before pushing.

### 🔴 Blacklisted Patterns (Must NEVER be staged or committed)
- **Environment & Secret Files:** `.env`, `.env.local`, `.env.*.local`, `.env.docker`, `.env.production`, `.jwt_secret`
- **Keys & Certificates:** `*.pem`, `*.key`, `id_rsa`, `id_ed25519`, `*.pkcs12`, `*.pfx`
- **Local Databases & Artifacts:** `*.db`, `*.sqlite3`, `.coverage`, `sentinel.db`
- **Hardcoded Credentials:** live JWT secrets, database passwords, API tokens, webhook secrets

### 🛠️ Execution Commands
```powershell
# 1. Confirm current branch (never push directly to main)
git branch --show-current
git status -sb

# 2. Scan tracked files & staged changes for secret/DB filenames
git diff --cached --name-only | Select-String -Pattern '(\.env($|\.)|\.pem$|\.key$|\.db$|\.sqlite3$|jwt_secret|credentials|secret)'

# 3. Inspect branch commit history against origin/develop
git log origin/develop..HEAD --name-only | Select-String -Pattern '(\.env($|\.)|\.pem$|\.key$|\.db$|\.sqlite3$|jwt_secret|credentials|secret)'

# 4. Inspect staged diff for hardcoded tokens or private keys
git diff --cached | Select-String -Pattern '(BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY|JWT_SECRET_KEY=(?!\$\{)|gho_|ghp_|sk_live_)'
```

> **Branch Policy (see `docs/devops/commit-safety-checklist.md`):**
> - `main`: Pull Request from `develop` **only** (direct push strictly blocked).
> - `develop`: Pull Request or audited merge from `feature/*`.
> - `feature/*`: Direct push allowed after passing Phases 1–3.

---

## Phase 2: Accidental Config, Lockfile & Local Override Check

Verify that local machine workarounds and unintended dependency mutations are excluded:

1. **Local Port & Dev Overrides:**
   - Check `run.bat`, `frontend/vite.config.ts`, and `docker-compose.yml` to ensure temporary local port overrides (e.g., `8001`, `8002`, `8080`) or `SEED_SAMPLE_USERS=true` were not accidentally staged.
   - Local Vite proxy overrides belong in gitignored `frontend/.env.local` (`VITE_API_PROXY_TARGET`).
2. **Dependency & Lockfile Parity:**
   - Backend: if `backend/requirements.txt` changed, ensure `backend/requirements.lock` stays in sync; otherwise revert stray edits.
   - Frontend: if no packages were intentionally added/updated, revert stray `frontend/package.json` / `frontend/package-lock.json` changes:
     ```powershell
     git checkout origin/develop -- frontend/package.json frontend/package-lock.json
     ```
3. **Build & Bundler Configs:**
   - Verify `frontend/tsconfig.json`, `frontend/tailwind.config.js`, `frontend/nginx.conf`, and `pyproject.toml` were not unintentionally altered.
4. **README Architecture Sync Check:**
   - If the branch adds or changes Docker services, ports, env vars, database/worker architecture, or directory structure, verify `README.md` matches before merging (test badges/counts inside `AUTO-TESTS-BADGE` / `AUTO-METRICS` auto-sync on `develop` merge via `.github/workflows/readme-sync.yml`).

---

## Phase 3: Quality Gates & Scope Isolation

Verify all modified files belong to the task scope and run the verification suite after final edits.

### 1. Branch Scope Check
```powershell
git diff --name-only origin/develop...HEAD
git diff --stat origin/develop...HEAD
```

### 2. Backend Quality Gates (`backend/`)
```powershell
.\backend\venv\Scripts\ruff check backend
.\backend\venv\Scripts\ruff format --check backend
cd backend; .\venv\Scripts\pytest --cov=app --cov-report=term-missing tests/
cd backend; .\venv\Scripts\alembic.exe check
```

### 3. Frontend Quality Gates (`frontend/`)
```powershell
cd frontend
npm run lint
npm run typecheck
npm test
npm run build
```

> If `docker-compose.yml`, `.github/workflows/ci.yml`, or `.github/dependabot.yml` changed, validate YAML syntax as well.

---

## Phase 4: Structured GitHub PR Description Generator

Always output the GitHub PR description wrapped in a single, dedicated raw ````markdown ... ```` code block so the user can copy-paste it directly into GitHub in one click. Fill in only directly observed commits, file stats, and command outputs from Phases 1–3.

Use the following template:

````markdown
## 📌 Pull Request: [Title of Feature / Fix]

**Branch:** `[current-branch-name]`  
**Target Branch:** `develop` (or `main` for release PRs)  
**Commit Range:** `origin/develop..HEAD`  
**Latest Commit:** `[short-hash]` — `[commit-subject]`  

---

### 📝 Overview
[Concise summary of the problem solved, root cause, or capability introduced]

---

### 🚀 Key Changes & Highlights
- **[Backend / Frontend / DevOps Component]**: [Concrete summary of changes]
- **[Backend / Frontend / DevOps Component]**: [Concrete summary of changes]

---

### 🛡️ Pre-Commit Security, Scope & Quality Checklist
- [x] Zero `.env`, private keys, `.db` files, or hardcoded secrets staged/committed
- [x] Zero unintended lockfile edits or local-only port overrides staged
- [x] Branch diff strictly scoped to target task (`origin/develop...HEAD`)
- [x] Backend checks passing (`ruff check`, `ruff format --check`, `pytest` — `[X] passed`, `[Y]%` coverage)
- [x] Frontend checks passing (`npm run lint`, `npm run typecheck`, `npm test`, `npm run build`)

---

### 📂 Files Changed ([N] Files)
| Category | File Path | Changes |
| :--- | :--- | :--- |
| **[Backend / Frontend / CI / Docs]** | `[path/to/file]` | `[+lines / -lines]` |

---

### 🧪 Verification Summary
```text
Ruff:     All checks passed
Pytest:   [X] passed ([Y]% coverage)
Frontend: eslint (0 errors) | tsc --noEmit (pass) | vitest ([Z] passed) | vite build (pass)
```

---

### 🏁 Final Pre-Commit Verdict: **APPROVED FOR PUSH / PR**
````
