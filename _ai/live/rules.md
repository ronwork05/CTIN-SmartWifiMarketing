# AI Operational Rules

> **Constitutional Precedence:** `AGENTS.md` and `Planning/` (`00-index.md`, `00..09`, `ADR-001..012`) always override this file and every imported agent skill whenever any conflict arises.

## 1. Single Source of Truth (SSOT)

- `Planning/` owns architecture, scope, acceptance criteria, test gates, ADRs, and checkpoint records.
- `_ai/` stores ephemeral execution state only. Never duplicate architecture, design specs, or ADR text inside `_ai/`; link to the relevant `Planning/` file instead.
- Note: `_templates/` from the upstream repository template is intentionally omitted in CTIN SWM because `Planning/00..09` and `Planning/checkpoints/` already provide the active baseline.

## 2. Tiered Reading & Forbidden Auto-Read Zones

- Start every session by reading only these 3 bootstrap files:
  1. `Planning/00-index.md`
  2. `_ai/live/handoff.md`
  3. `_ai/live/active-task.md`
- Open detailed documents in `Planning/` only when directly relevant to the active task.
- **Never auto-read** the following paths unless explicitly instructed by the user:
  - `_ai/archive/`
  - `_ai/sandbox/`
  - `Planning/docs/` (historical read-only references; NOT the active baseline)
  - `references/`
  - Lockfiles (`package-lock.json`, `pnpm-lock.yaml`, `yarn.lock`, `poetry.lock`, `uv.lock`, `Cargo.lock`, `go.sum`)

## 3. Fail-Fast & Auto-Fix First

- Always run automated formatters and linters first before spending reasoning tokens on remaining errors.
- Follow the strict verification order: `lint/format` -> `typecheck` -> `test` -> `build` -> `invariants` (`check_zero_vendor_branching.py`, `check_redaction.py`).
- Stop and fix Tier 1 failures (formatting, secrets, markdownlint, YAML/JSON syntax, Redaction) before investigating higher-layer logic failures.

## 4. End-of-Session Handoff Contract

Before ending a session or switching tasks:

1. Overwrite `_ai/live/handoff.md` in place (strictly `<60` lines) with: `Completed`, `Modified Files`, `Lint & Test Results`, `Open Blockers`, and `Suggested Next Step`.
2. When switching tasks, archive the finished `_ai/live/active-task.md` summary into `_ai/archive/<YYYY-MM-DD>-<task-slug>.md`, then overwrite `_ai/live/active-task.md` for the new task.
3. Update affected `Planning/` documents whenever architecture, scope, ADRs, or checkpoint status change.

## 5. Repository Hygiene, Invariants & PO Gate

- Never commit `.env` files, secrets, API keys, RADIUS shared secrets, TLS private keys/certs, personal paths, raw PII, raw MACs, or internal IPv4/VLAN/Serial/hostnames (`INV-4`, `Planning/06` §5.2).
- Never commit scratch files inside `_ai/sandbox/` (only `_ai/sandbox/.gitkeep` may be tracked).
- Preserve UTF-8 encoding and LF (`\n`) line endings on all text files (except `*.bat`/`*.cmd`).
- **PO Sign-off Gate:** Never execute `git merge` into `main`, `git tag`, `git push`, ADR/scope changes, or PO sign-off edits in `Planning/06-lab-test-matrix-and-acceptance.md` §6.1–6.3 without explicit PO confirmation.

## 6. Project Persona Skills (On-Demand Loading)

- **On-Demand Loading rule:** Read `.agents/agency-agents/skills/<slug>/SKILL.md` **only** when the active task matches its trigger below or when explicitly invoked by slug. Never bulk-load all skills into every session.
- **Sync boundary:** `.agents/agency-agents/` is **not** synced to Google Drive / NotebookLM; Gemini discovers available personas through this compact index.

### Project Persona Skills Index (16 Active: 8 Core + 8 Extended)

| Slug | Tier | Trigger / When to use |
| :--- | :--- | :--- |
| `agency-software-architect` | Core | System/module architecture, boundaries, design trade-offs, ADRs (`ADR-011`) |
| `agency-backend-architect` | Core | `backend/src/swm/` modular monolith, FastAPI/SQLAlchemy APIs, `VendorAdapter` |
| `agency-security-architect` | Core | `INV-2` threat modeling, Zero-Trust, Fail-Closed trust boundaries |
| `agency-privacy-engineer` | Core | `INV-4` PII encryption/masking, append-only consent, Redaction 7/7 |
| `agency-database-optimizer` | Core | PostgreSQL 16 indexing, query plans, additive Alembic migrations |
| `agency-devops-automator` | Core | CI/CD pipelines, Docker/Compose automation, container hygiene, rollback tooling |
| `agency-git-workflow-master` | Core | Branch/commit/worktree hygiene guidance only (no unilateral merge/tag/push) |
| `agency-reality-checker` | Core (RO) | Evidence-based readiness audit & DoD verification (defaults to `NEEDS WORK`) |
| `agency-network-engineer` | Extended | AP22, VLAN, ACL, Walled Garden, and FreeRADIUS network connectivity |
| `agency-sre` | Extended | VM, Docker Compose runtime, SLOs, backup, and rollback (`< 15 min` RTO) |
| `agency-data-engineer` | Extended | Analytics event ingestion, ETL, KPI aggregation, data contracts |
| `agency-frontend-developer` | Extended | CP2 Portal SSR (Jinja2 + HTMX) and CP3 `admin-ui` (Next.js + Tailwind) |
| `agency-ux-architect` | Extended | Mobile-first Captive Portal CNA flows and Admin UI information architecture |
| `agency-api-tester` | Extended | Automated API, contract, replay-protection, and fail-closed tests |
| `agency-code-reviewer` | Extended (RO) | Read-only PR/diff review verifying `INV-1..5`, boundaries, and Redaction 7/7 |
| `agency-evidence-collector` | Extended (RO) | Read-only evidence verification, `UTC ±5s` log reconciliation, acceptance packets |
