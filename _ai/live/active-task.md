# Active Task

> Evergreen file — **overwrite in place** when switching tasks. Before overwriting, archive the completed task summary to `_ai/archive/<YYYY-MM-DD>-<task-slug>.md`. Do not duplicate architecture or ADR text here; link to `Planning/`.

## Metadata

- **Task ID:** `REPO-STD-001`
- **Title:** Standardize repository structure against `Repo-Template` (`stack/lab-infra`)
- **Status:** `done` (`idle` | `in_progress` | `blocked` | `done`)
- **Branch:** `chore/repo-structure-standardization`
- **Owner:** Repository Governance / PO Review
- **Updated:** `2026-12-30`

## Objective

- Align `CTIN-SmartWifiMarketing` governance, AI operational layer (`_ai/`), `Planning/` layout, and hybrid Tier 1+2 hygiene/CI tooling with `Repo-Template` (`stack/lab-infra`) while keeping zero changes to `backend/`, `tests/`, and `infra/`.

## Scope & Non-Goals

- **In scope:** `_ai/`, `AGENTS.md`, `.github/copilot-instructions.md`, `.github/PULL_REQUEST_TEMPLATE.md`, 2 added Core skills, `Planning/00-index.md`, `Planning/00-workflow-guide.md`, `Planning/checkpoints/`, hybrid linter/CI configs, `Makefile`, `CHANGELOG.md`, `README.md`.
- **Out of scope:** `backend/**`, `tests/**`, `infra/**`, Google Drive sync, `_templates/`, `git merge`/`tag`/`push`.

## Checklist

- [x] Add `_ai/` live layer, `.github/` templates, updated `AGENTS.md`, and 2 Core skills (`Q4-C`, `Q6-A`).
- [x] Reorganize `Planning/00-index.md`, `Planning/00-workflow-guide.md`, and `Planning/checkpoints/` (`Q2-B`, `Q5-A+C`).
- [x] Merge hybrid linters, CI checks, `Makefile`, and `CHANGELOG.md` (`Q3-A`).
- [x] Update `README.md` and run full verification suite.
- [x] Update `_ai/live/handoff.md` (`<60` lines) and stop at PO Sign-off Gate.

## Verification Commands

```bash
git diff --stat main..HEAD
python infra/scripts/check_zero_vendor_branching.py backend/src/swm --format text
python infra/scripts/check_redaction.py . --exclude "tests/*" --exclude "Planning/docs/*" --format text
ruff check --config backend/pyproject.toml backend/src backend/alembic infra/scripts tests
mypy --config-file backend/pyproject.toml backend/src/swm backend/alembic infra/scripts tests
pytest -c backend/pyproject.toml tests/unit tests/contract tests/integration/test_portal_flow_fail_closed.py tests/integration/test_capability_truth_and_static_checks.py
docker compose -f infra/docker-compose.yml config -q
yamllint -c .yamllint.yml .
markdownlint-cli2 --config .markdownlint.json "*.md" "Planning/00-index.md" "Planning/00-workflow-guide.md" "_ai/live/*.md" ".github/*.md"
```

## References

- SSOT Index: [Planning/00-index.md](../../Planning/00-index.md)
- AI Rules: [_ai/live/rules.md](./rules.md)
- CP1 Acceptance Packet: [cp1-acceptance-packet.md](../../Planning/checkpoints/cp1-acceptance-packet.md)
