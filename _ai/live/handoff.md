# Session Handoff

> Evergreen file — **overwrite in place** at the end of every session (strictly `<60` lines). Do not duplicate architecture or ADR text here; link to `Planning/`.

- **Last Updated:** `2026-12-30`
- **Branch:** `chore/repo-structure-standardization` (branched from `main` at `4b33efb`, post-`v0.1.0-cp1` `dd6a210`)
- **Active Task:** [active-task.md](./active-task.md) (`done`)
- **SSOT Index:** [00-index.md](../../Planning/00-index.md)

## Completed

- Standardized repo structure against `Repo-Template` (`stack/lab-infra`) under PO decisions `Q1-A, Q2-B, Q3-A, Q4-C, Q5-A+C, Q6-A, Q7-A` with **0 changes** to `backend/`, `tests/`, or `infra/`.
- Commit 1 (`079d22c`): Added `_ai/` live layer, `.github/copilot-instructions.md`, `.github/PULL_REQUEST_TEMPLATE.md`, updated `AGENTS.md`, and added 2 Core skills (`agency-software-architect`, `agency-reality-checker`; 16 total active).
- Commit 2 (`97e7f08`): Converted `Planning/README.md` to `Planning/00-index.md`, added `Planning/00-workflow-guide.md`, moved CP1 docs into `Planning/checkpoints/`, and fixed all relative links (only line 135 link target changed in `Planning/06`).
- Commit 3 (`73a9ff3`): Added `.editorconfig`, `.yamllint.yml`, `.markdownlint.json`, `.markdownlint-cli2.jsonc`, `Makefile`, `CHANGELOG.md`; expanded `.gitattributes`, `.gitignore`, `.pre-commit-config.yaml`, and `.github/workflows/ci.yml`.
- Commit 4 (`11e9277`): Aligned `README.md`, `_ai/live/active-task.md`, and `_ai/live/handoff.md`.
- Commit 5 (`ed5a0ec`): Recorded local Hadolint and `pre-commit run --all-files` verification.
- PR #19 fix: Switched Markdown linting to native `.markdownlint-cli2.jsonc` (`"**/*.md"`), fixed `.pre-commit-config.yaml` exclude regex for `Planning/00-index.md` / `00-workflow-guide.md`, and removed unused `docs_governance` filter in `ci.yml`.

## Modified Files

- Governance/AI: `AGENTS.md`, `_ai/live/{rules,handoff,active-task}.md`, `_ai/{archive,sandbox}/.gitkeep`, `.github/{copilot-instructions,PULL_REQUEST_TEMPLATE}.md`, `.agents/{skills.json,agency-agents/MANIFEST.json}`, 2 new Core `SKILL.md` files.
- Planning/Root: `Planning/00-index.md`, `Planning/00-workflow-guide.md`, `Planning/checkpoints/*`, `Planning/{00-brainstorm,03-system-design-document,06-lab-test-matrix-and-acceptance}.md` (links only), `README.md`, `CHANGELOG.md`, `Makefile`.
- Hygiene/CI: `.editorconfig`, `.gitattributes`, `.gitignore`, `.yamllint.yml`, `.markdownlint.json`, `.markdownlint-cli2.jsonc`, `.pre-commit-config.yaml`, `.github/workflows/ci.yml`.

## Lint & Test Results

- `check_zero_vendor_branching.py`: `PASS` (`50` files, `0` findings)
- `check_redaction.py`: `PASS` (`161` files, `0` findings)
- `ruff check` / `ruff format --check`: `PASS` (`78` files)
- `mypy --strict`: `PASS` (`78` source files)
- `pytest` (offline suite): `376 passed, 1 skipped` (`18.37s`)
- `docker compose -f infra/docker-compose.yml config -q`: `PASS`
- `yamllint -c .yamllint.yml .`: `PASS` (`0` errors, `2` long-line warnings)
- `shellcheck --severity=warning`: `PASS` (`7` scripts)
- `hadolint` (`hadolint/hadolint:v2.12.0 --failure-threshold error`): `PASS` (`backend/Dockerfile`: `0` issues; `infra/freeradius/Dockerfile`: `0` errors, `2` warnings `DL3008`/`DL3003`, `1` info `DL3059` — untouched per guardrail)
- `markdownlint-cli2` (governed docs): `PASS` (`10` files, `0` issues)
- `pre-commit run --all-files`: `PASS` (`17` passed, `2` no-files skipped; includes `hadolint-docker`, `gitleaks`, `markdownlint-cli2`, `yamllint`, `shellcheck`)
- Relative link integrity check: `PASS` (`144` links, `0` broken)

## Open Blockers

- Two historical comments in `backend/src/swm/db/seed.py:4` and `infra/scripts/gen_lab_ca.sh:6` still mention `Planning/README` (intentionally untouched per zero-core-code-change guardrail).

## Suggested Next Step

1. PO reviews branch `chore/repo-structure-standardization` and approves merge to `main` (PO Sign-off Gate — no auto-merge/tag/push performed).
2. Begin **Checkpoint 2 (CP2)** planning in `Planning/checkpoints/`.
