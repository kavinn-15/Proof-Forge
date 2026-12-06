# ProofForge Requirement Traceability Matrix

| Phase / Requirement | Target File(s) | Status | Verification Evidence |
| :--- | :--- | :--- | :--- |
| **Phase 1**: Complete Audit & Traceability | `AUDIT_REPORT.md`, `REQUIREMENT_TRACEABILITY.md` | Implemented | Created in workspace |
| **Phase 2**: Config, Requirements, Prompts, Dirs | `config.py`, `config/settings.yaml`, `requirements.txt`, `prompts/*.txt`, `logs/`, `reports/` | Implemented | Verified by `tests/test_config_and_task_generator.py` |
| **Phase 2**: `task_generator.py` | `src/task_generator.py` | Implemented | Verified by unit tests |
| **Phase 3**: `pallets/click` Clone, 40-char SHA, AST, Gap Atlas | `src/repository_manager.py`, `src/repository_analyzer.py`, `src/gap_miner.py` | Implemented (Docker baseline blocked by missing Docker) | Unit tests pass; real `pallets/click` AST + Gap Atlas executed |
| **Phase 3**: 15+ Candidates, Filtering, 5 Selected, Similarity Matrix | `src/feature_discovery.py` | Implemented | Unit tests + real `pallets/click` discovery output |
| **Phase 4**: Deterministic Spec Compiler (`R1..R3`, `instruction.md`, tests, mutants) | `src/spec_compiler.py` | Implemented | `tests/test_spec_compiler.py` passes |
| **Phase 5**: LLM Roles, Pydantic, Cache, Cost Cap, `git apply --check`, Retries | `src/llm_client.py`, `src/solution_generator.py`, `src/test_generator.py` | Implemented (Live LLM blocked by missing `.env` key) | `tests/test_solution_and_test_generator.py` passes |
| **Phase 6**: Real Mutant Patch Generation, ≥80% Kill Rate, Traceability, 3× Oracle | `src/mutation_checker.py`, `main.py` | Implemented (Docker execution blocked by missing Docker) | `tests/test_mutation_and_quality_checker.py` passes |
| **Phase 7**: `harbor_builder.py` & `validation_engine.py` | `src/harbor_builder.py`, `src/validation_engine.py` | Guarded / Blocked on Harbor `0.25.x` + Docker | Raises `HarborNotInstalledError` without inventing `task.toml`; crash classifier unit-tested |
| **Phase 8**: Hash-chained Ledger, `verify-ledger`, `run_manifest.json` | `src/ledger.py`, `main.py` | Implemented & Verified | `python main.py verify-ledger` exits `0`; `tests/test_ledger.py` passes |
| **Phase 9**: `PASSPORT.md`, `PASSPORT.html`, `report.json`, `REPORT.md` | `src/report_generator.py` | Implemented & Verified | `tests/test_report_generator.py` passes |
| **Phase 10**: 10-section Streamlit + Plotly Dashboard | `app.py` | Implemented & Verified | `tests/test_report_generator.py` syntax/sections check |
| **Phase 11–13**: Security, Tests, Demo Script, README | `README.md`, `DEMO_SCRIPT.md`, `tests/*.py` | Implemented | Full `pytest` suite passes |
