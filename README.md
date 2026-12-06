# ProofForge

Automated pipeline that generates 5 Harbor-compatible coding tasks from `pallets/click` (Python, `pytest`), runs mutation and quality gates, validates NOP/Oracle runs in Docker via Harbor `0.25.x`, and records every step in an append-only SHA-256 hash-chained ledger.

## Architecture & Project Layout

- `main.py` — Pipeline CLI (`run`, `baseline`, `verify-ledger`, `--resume`, `--task N`, `--skip-llm-cache`)
- `server.py` — Authenticated Flask API server (SQLite sessions, CSRF protection, OTP verification, Google/Microsoft/Apple OAuth 2.0, SMTP email delivery) powering the React + Vite dashboard
- `frontend/` — React + Vite dashboard (11 navigation views, ChatGPT-inspired collapsible sidebar & floating account menu, multi-login auth UI)
- `app.py` — Legacy Streamlit + Plotly dashboard (retained for reference; active UI is `frontend/` + `server.py`)
- `src/` — Stage & security modules (`repository_manager.py`, `repository_analyzer.py`, `gap_miner.py`, `feature_discovery.py`, `spec_compiler.py`, `task_generator.py`, `llm_client.py`, `solution_generator.py`, `test_generator.py`, `mutation_checker.py`, `quality_checker.py`, `harbor_builder.py`, `validation_engine.py`, `ledger.py`, `report_generator.py`, `auth_db.py`, `email_service.py`, `oauth_providers.py`)
- `prompts/` — Prompt templates
- `generated_tasks/` — Generated task packages (`task_1`..`task_5`) with `spec.json`, `instruction.md`, `solution.patch`, `mutants.json`, `task.toml`, `PASSPORT.md`, `PASSPORT.html`
- `validation_results/` — Baseline, gap evidence, discovery, mutation, quality, Harbor logs, and final reports (`report.json`, `REPORT.md`)
- `ledger/ledger.jsonl` — Append-only SHA-256 hash-chained audit ledger (`84` verified entries)
- `run_manifest.json` — Run manifest (base commit, Harbor version, image digests, model names, prompt hashes, ledger head)
- `tests/` — Automated test suite (`61 passed`)

## Prerequisites

- Python 3.11+ (`pip install -r requirements.txt`)
- Node.js 18+ (`npm --prefix frontend install`)
- Git
- Docker + Harbor `0.25.x` (`pip install "harbor>=0.25,<0.26"`) for live container baseline and NOP/Oracle runs
- `.env` copied from `.env.example`

## Security & Authentication Setup (Windows PowerShell)

```powershell
# 1. Configure environment variables
Copy-Item .env.example .env

# 2. Bootstrap an administrator account (min 12 chars, upper/lower/digit/special)
python server.py bootstrap-admin

# 3. For production, set PROOFFORGE_ENV=production and a 32+ char PROOFFORGE_SECRET_KEY in .env
```

- **Email OTP & Password Reset:** Configure `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `EMAIL_FROM`, and `EMAIL_FROM_NAME` in `.env`.
- **OAuth Providers:** Configure `GOOGLE_CLIENT_ID`/`SECRET`, `MICROSOFT_CLIENT_ID`/`SECRET`, or `APPLE_*` in `.env`.

## Commands (Windows PowerShell)

```powershell
# Verify syntax & run full test suite
python -m compileall -q main.py app.py server.py config.py src tests
python -m pytest -v

# Build and launch React + Vite dashboard + Flask API
npm --prefix frontend run build
python server.py
npm --prefix frontend run dev

# Run pipeline & verify ledger
python main.py run
python main.py run --resume --task 1
python main.py verify-ledger
```

## Known Limitations

- Live Docker baseline, mutation containers, and Harbor NOP/Oracle container runs require Docker and `harbor` CLI on `PATH`; on hosts without Docker/Harbor, those live container steps are marked `BLOCKED` while preserving historical `validation_results/`.
- Live OAuth and SMTP email delivery require valid provider credentials in `.env`.
