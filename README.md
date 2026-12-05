# ProofForge

Automated pipeline that generates 5 Harbor-compatible coding tasks from `pallets/click` (Python, `pytest`), runs mutation and quality gates, validates NOP/Oracle runs in Docker via Harbor `0.25.x`, and records every step in a hash-chained ledger.

## Project Layout

- `main.py` — Pipeline CLI (`run`, `baseline`, `verify-ledger`, `--resume`, `--task N`, `--skip-llm-cache`)
- `app.py` — 9-page Streamlit + Plotly dashboard
- `src/` — Stage modules (`repository_manager.py`, `repository_analyzer.py`, `gap_miner.py`, `feature_discovery.py`, `spec_compiler.py`, `llm_client.py`, `solution_generator.py`, `test_generator.py`, `mutation_checker.py`, `quality_checker.py`, `ledger.py`, `report_generator.py`)
- `prompts/` — Prompt templates
- `generated_tasks/` — Generated task packages (`task_1`..`task_5`) and `PASSPORT.md`
- `validation_results/` — Baseline, gap evidence, discovery, mutation, quality, and final reports (`report.json`, `REPORT.md`)
- `ledger/ledger.jsonl` — Append-only SHA-256 hash-chained audit ledger
- `run_manifest.json` — Run manifest (base commit, Harbor version, image digests, model names, prompt hashes)
- `tests/` — Unit test suite

## Prerequisites

- Python 3.11+ (`pytest`, `streamlit`, `plotly`, `pydantic`, `python-dotenv`, `openai`, `google-genai`)
- Git
- Docker (running daemon)
- Harbor `0.25.x` (`harbor` CLI on `PATH`)
- `.env` file copied from `.env.example` with `OPENAI_API_KEY` or `GEMINI_API_KEY`

## Commands (Windows PowerShell)

```powershell
# 1. Configure credentials
Copy-Item .env.example .env

# 2. Run unit tests
python -m pytest -v

# 3. Run full pipeline (or resume / target a single task / bypass LLM cache)
python main.py run
python main.py run --resume --task 1
python main.py run --skip-llm-cache

# 4. Run baseline only
python main.py baseline

# 5. Verify hash-chained ledger integrity
python main.py verify-ledger

# 6. Launch Streamlit + Plotly dashboard
streamlit run app.py
```

## Commands (Linux / macOS Bash)

```bash
# 1. Configure credentials
cp .env.example .env

# 2. Run unit tests
python3 -m pytest -v

# 3. Run full pipeline (or resume / target a single task / bypass LLM cache)
python3 main.py run
python3 main.py run --resume --task 1
python3 main.py run --skip-llm-cache

# 4. Run baseline only
python3 main.py baseline

# 5. Verify hash-chained ledger integrity
python3 main.py verify-ledger

# 6. Launch Streamlit + Plotly dashboard
streamlit run app.py
```
