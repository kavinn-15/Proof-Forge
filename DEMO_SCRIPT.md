# ProofForge 5–7 Minute Demonstration Script

## 0:00 – 1:00 | Problem & Architecture Overview
- Show project structure (`main.py`, `app.py`, `config.py`, `config/settings.yaml`, `src/` stage modules, `prompts/`, `ledger/ledger.jsonl`, `run_manifest.json`).
- Explain the end-to-end pipeline: `pallets/click` checkout (40-char SHA) → AST & Gap Atlas → Feature Discovery (15+ candidates → 5 selected across ≥ 4 categories) → Spec Compiler → Reference Patch & Test Generation → Mutant Gauntlet (≥ 80% kill rate, 3× Oracle determinism) → Harbor 0.25.x NOP/Oracle validation → Hash-chained Ledger & Passports.

## 1:00 – 2:30 | Real `pallets/click` Analysis, Gap Atlas & Feature Discovery
- Show `repos/click` checked out at tag `8.5.1` (`cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`).
- Open Streamlit dashboard (`streamlit run app.py` at `http://localhost:8501`):
  - **Repository Analysis**: 91 indexed Python modules, class/function symbol counts.
  - **Gap Atlas**: 76 mined evidence items with exact `file:line` provenance (`sibling_asymmetry`, `not_implemented`, `todo_fixme`, `skipped_or_xfail_test`, `not_supported_docstring`).
  - **Feature Discovery**: 18 generated candidates, explicit rejection reasons, 5 selected tasks across 5 categories, and the 5×5 similarity heatmap.

## 2:30 – 4:00 | Compiled Specs, Instructions & Quality Gates
- Open `Generated Tasks` in the dashboard or inspect `generated_tasks/task_1..5/`:
  - `spec.json` (`R1..R3` with examples and edge cases)
  - `instruction.md` (states every tested requirement ID without leaking solution diffs or `CliRunner`/`pytest` internals)
  - `test_*.py` (`CliRunner`, `Hypothesis` property tests, `@pytest.mark.requirement(...)` tags)
  - `mutants.json` (requirement-linked mutants)
  - `PASSPORT.md` & `PASSPORT.html` + ZIP package download.

## 4:00 – 5:30 | Hash-Chained Ledger, Reports & Test Suite
- Run `python main.py verify-ledger` in terminal and click **Verify Ledger Integrity** in the **Evidence Ledger** dashboard tab.
- Show `run_manifest.json` (40-char SHA, prompt hashes, ledger head hash).
- Run `python -m pytest -v` to demonstrate all unit and integration tests passing.

## 5:30 – 6:30 | Full Harbor & Docker Execution (Once Environment Is Provisioned)
- Explain how `harbor_builder.py`, `validation_engine.py`, and `mutation_checker.py` execute in Docker and Harbor `0.25.x` (`harbor run -p <task_dir> -a nop ...` → `0.0`, `harbor run -p <task_dir> -a oracle ...` → `1.0`) once Docker Desktop, Harbor `0.25.x`, and `.env` LLM credentials are provided.
