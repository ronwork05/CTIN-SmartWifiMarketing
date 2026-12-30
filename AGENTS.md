# CTIN Smart WiFi Marketing (SWM) — Constitutional Rules (`AGENTS.md`)

> **Status:** Active Baseline v2.0 (Clean-Slate Rebuild) · **Scope:** Entire repository (`always_on`)
> **Canonical Sources:** `README.md`, `Planning/00-index.md`, `Planning/00-workflow-guide.md`, `Planning/00..09`, `ADR-001..ADR-012`, `Planning/checkpoints/checkpoint-1-execution-plan.md`, `Planning/checkpoints/cp1-acceptance-packet.md`.

> [!IMPORTANT]
> **Session Bootstrap (Tiered Reading):** Before taking any action, read and strictly follow [`_ai/live/rules.md`](./_ai/live/rules.md). Start every session by reading only these 3 bootstrap files:
> 1. [`Planning/00-index.md`](./Planning/00-index.md)
> 2. [`_ai/live/handoff.md`](./_ai/live/handoff.md)
> 3. [`_ai/live/active-task.md`](./_ai/live/active-task.md)

## 1. Constitutional Supremacy (Precedence Rule)

1. `Planning/` (`00-index.md`, `00..09`, `ADR-001..012`) and this `AGENTS.md` file ALWAYS override every imported agent persona, skill, template, or example (including `.agents/agency-agents/skills/*` and `_ai/*`) whenever any conflict arises.
2. Historical docs under `Planning/docs/` are strictly read-only references and are NOT the active design baseline.
3. No agent may invent or fabricate unmeasured Lab values (`A-LAB-01..06`, AP22 `HTML_FORM_POST` parameters). Keep unverified items labeled `Open` or `UNKNOWN`.

## 2. Five Architectural Invariants (`INV-1..5`)

- **`INV-1` — Control/Data Plane Separation:** Clicking "Connect WiFi" or submitting a form (`GRANT_INITIATED`, `network_sessions.lifecycle_state = PENDING`) does NOT grant or prove Internet access. `ACTIVE` requires Data Plane confirmation (RADIUS Accounting `Start` or AP evidence). Always keep `lifecycle_state` separate from `observation_state`.
- **`INV-2` — Zero-Trust & Fail-Closed:** Never trust client-supplied `tenant_id`, `location_id`, or `grant_url`. Resolve identity and bindings server-side against `allowed_grant_hosts_json` (`https` only). On any failure (expired/replayed token, DB, Adapter, RADIUS, Nginx), remain blocked (Fail-Closed). NEVER enable Fail-Open or bypass modes.
- **`INV-3` — Capability Truth:** Gate all device operations through `Supported / Unsupported / Unknown`. On HPE Instant On AP22 (FW `3.4.2.0`), Tier 2 controls are `UNSUPPORTED` and telemetry is `UNKNOWN` (raise `AdapterNotSupportedError`). The `mock` adapter is restricted to `dev`/`ci` and NEVER replaces the real AP22 `3/3` OS (`iOS`, `Android`, `Windows`) hardware gate.
- **`INV-4` — Privacy-by-Design & Redaction 7/7:** Separate `ACCESS_TERMS` (mandatory) from `MARKETING` (optional, default unchecked). `consent_evidences` is strictly append-only (withdraw inserts a `WITHDRAWN` record; NEVER `UPDATE`/`DELETE`). Encrypt PII at-rest and mask by default (`09***123`). Zero `.env` files, private keys/certs, credentials, raw PII, raw MACs, or internal IPv4/VLAN/Serial/hostnames in logs, `analytics_events`, repo files, or agent configs. Follow `Planning/06` §5.2 placeholders (`<lab-ip>`, `<guest-vlan-id>`, `<portal-domain>`, `<ap22-mgmt-ip>`).
- **`INV-5` — Vendor-Agnostic Core:** Maintain zero `if vendor == ...` branching in `backend/src/swm/` outside `adapters/`.

## 3. Domain Boundaries & Data Honesty

- **Architecture (`ADR-011`):** Modular Monolith (`backend/`, `infra/`, `tests/`, `Planning/`, plus `admin-ui/` from CP2/CP3) with 7 logical modules. Do NOT split into microservices without a PO-approved ADR.
- **Canonical Data Model (`ADR-010`):** 18-table domain model activated additively via Alembic `m001..m003` with tested `downgrade`. Do NOT resurrect PoC names (`projects`, `deployment_sites`, `portal_sessions`, `audit_events`).
- **In-Core vs Integration Hooks (`ADR-006`):** Keep CRM automation, POS/order systems, and bulk Email/SMS outside core; integrate via `source_channel`, `integration_outbox` / Webhook, and Export API.
- **2-Tier Identity Separation (`ADR-004`):** NEVER merge `Device Visits` (`client_mac_hash`) with `Returning Lead` (`identifier_hash` + `assurance_level`). NEVER merge two `leads` by MAC address.
- **Data Truth & UTC:** When a data source or capability is missing, return `N/A` (with `data_as_of` and `coverage`), NEVER fabricate `0`. Keep cohort CTR separate from event-count CTR. Store and reconcile all timestamps strictly in **UTC**.

## 4. Multi-Agent Anti-Conflict Operating Rules

### 4.1 Single Write-Owner per Surface

Only one designated role owns writes for each surface at a time; cross-surface edits require handoff rather than silent modification:

- **Active Core Surfaces (installed):**
  - `agency-devops-automator` — CI/CD workflows, container/ops automation, and rollback tooling.
  - `agency-git-workflow-master` — Branch/commit hygiene guidance only (no unilateral merge/tag/push).
  - `agency-backend-architect` — `backend/src/swm/` modular monolith & `VendorAdapter` architecture.
  - `agency-software-architect` — System-level architecture boundaries, domain modeling, and ADR trade-off analysis.
  - `agency-security-architect` — `INV-2` threat modeling, trust boundaries, and security architecture reviews.
  - `agency-privacy-engineer` — `INV-4` PII classification, consent enforcement, retention, and redaction controls.
  - `agency-database-optimizer` — PostgreSQL 16 schema indexing, query plans, and Alembic migration performance.
- **Active Extended Surfaces (installed — strictly segregated):**
  - `Network Engineer` (network / AP22 / VLAN / ACL / RADIUS config) ≠ `SRE` (VM / container / Docker Compose / backup & rollback) ≠ `Data Engineer` (DB / ETL / analytics pipeline) ≠ `Frontend Developer` (UI code: Portal SSR / Next.js Admin UI).
  - `API Tester` owns automated API/contract/fail-closed tests; `UX Architect` owns UX flows/specs only.

### 4.2 Reviewer vs Executor Separation

- `Code Reviewer`, `Evidence Collector`, and `Reality Checker` (`agency-reality-checker`) are strictly read-only reviewers/verifiers/packagers.
- Reviewers audit diffs, verify evidence, challenge readiness claims, and package checklists; they NEVER execute merges, tags, pushes, or sign off on behalf of PO in `Planning/06-lab-test-matrix-and-acceptance.md` §6.1 (or §6.2/§6.3).

## 5. PO Sign-off Gate

- **PO / Researcher** is the sole approver for Checkpoint sign-offs, ADR or scope changes, `git merge` into `main`, `git tag` releases, and `git push`.
- Automated CI checks NEVER substitute for the AP22 `3/3` OS hardware gate, live `UTC ±5s` log reconciliation, rollback drill (`< 15 min` RTO), or PO sign-off.
- Stop and request explicit PO confirmation before performing any gated Git, Release, ADR, or `Planning/06` action.
