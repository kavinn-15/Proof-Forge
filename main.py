"""ProofForge CLI entry point wiring all pipeline stages."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from dataclasses import asdict
from pathlib import Path

from dotenv import load_dotenv

from src.feature_discovery import FeatureCandidate, FeatureDiscovery
from src.gap_miner import GapEvidence, GapMiner
from src.harbor_builder import HarborBuilder
from src.ledger import append_entry, verify_ledger, write_run_manifest
from src.llm_client import CachedLLMClient
from src.mutation_checker import MutationChecker, generate_mutant_patches
from src.quality_checker import QualityChecker
from src.report_generator import ReportGenerator
from src.repository_analyzer import RepositoryAnalyzer
from src.repository_manager import RepoSnapshot, RepositoryManager
from src.solution_generator import SolutionGenerator, check_patch_with_git_apply
from src.spec_compiler import SpecCompiler
from src.test_generator import TestGenerator, run_tests_in_temp_copy
from src.validation_engine import ValidationEngine


def _add_pipeline_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Reuse existing stage artifacts and skip already-completed tasks.",
    )
    parser.add_argument(
        "--task",
        type=int,
        choices=[1, 2, 3, 4, 5],
        default=None,
        help="Run or resume only task N (1-5).",
    )
    parser.add_argument(
        "--skip-llm-cache",
        action="store_true",
        help="Bypass the prompt-hash LLM disk cache.",
    )
    parser.add_argument(
        "--repo-url",
        default="https://github.com/pallets/click.git",
        help="GitHub repository URL to clone and analyze.",
    )
    parser.add_argument(
        "--ref",
        default=None,
        help="Branch, tag, or commit SHA to check out.",
    )
    parser.add_argument(
        "--tag",
        default=None,
        help="Stable release tag to check out (defaults to latest stable tag).",
    )
    parser.add_argument(
        "--clone-dir",
        default=str(Path("repos") / "click"),
        help="Directory where pallets/click will be cloned.",
    )
    parser.add_argument(
        "--tasks-dir",
        default="generated_tasks",
        help="Output directory for generated tasks.",
    )
    parser.add_argument(
        "--validation-dir",
        default="validation_results",
        help="Output directory for validation and report artifacts.",
    )
    parser.add_argument(
        "--ledger",
        default=str(Path("ledger") / "ledger.jsonl"),
        help="Path to the hash-chained JSONL ledger.",
    )
    parser.add_argument(
        "--max-cost-usd",
        type=float,
        default=2.0,
        help="Maximum cumulative LLM spend in USD.",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="proofforge",
        description="Automated pipeline for generating and validating Harbor tasks from pallets/click.",
    )
    _add_pipeline_flags(parser)
    subparsers = parser.add_subparsers(dest="subcommand")

    run_parser = subparsers.add_parser(
        "run",
        help="Run the full ProofForge pipeline.",
    )
    _add_pipeline_flags(run_parser)

    baseline_parser = subparsers.add_parser(
        "baseline",
        help="Clone pallets/click at a stable tag and run baseline pytest in Docker.",
    )
    baseline_parser.add_argument(
        "--repo-url",
        default="https://github.com/pallets/click.git",
        help="GitHub repository URL to clone and analyze.",
    )
    baseline_parser.add_argument(
        "--ref",
        default=None,
        help="Branch, tag, or commit SHA to check out.",
    )
    baseline_parser.add_argument(
        "--tag",
        default=None,
        help="Stable release tag of pallets/click to check out (defaults to latest stable tag).",
    )
    baseline_parser.add_argument(
        "--clone-dir",
        default=str(Path("repos") / "click"),
        help="Directory where pallets/click will be cloned.",
    )
    baseline_parser.add_argument(
        "--baseline-output",
        default=str(Path("validation_results") / "baseline.json"),
        help="Path to write baseline Docker test results.",
    )
    baseline_parser.add_argument(
        "--ledger",
        default=str(Path("ledger") / "ledger.jsonl"),
        help="Path to the hash-chained JSONL ledger.",
    )

    verify_parser = subparsers.add_parser(
        "verify-ledger",
        help="Verify the hash chain of ledger/ledger.jsonl.",
    )
    verify_parser.add_argument(
        "--ledger",
        default=str(Path("ledger") / "ledger.jsonl"),
        help="Path to the hash-chained JSONL ledger.",
    )

    return parser


def _run_baseline(args: argparse.Namespace) -> int:
    manager = RepositoryManager(
        repo_url=getattr(args, "repo_url", "https://github.com/pallets/click.git"),
        clone_dir=args.clone_dir,
    )
    snapshot, result, saved_path = manager.run(
        tag=args.tag,
        ref=getattr(args, "ref", None),
        output_path=args.baseline_output,
    )
    append_entry(
        command=f"python main.py baseline --clone-dir {args.clone_dir}",
        exit_code=0 if result.passed else 1,
        key_results={
            "tag": snapshot.tag,
            "sha40": snapshot.sha40,
            "passed": result.passed,
            "summary": result.summary,
        },
        log_path=str(saved_path),
        ledger_path=args.ledger,
    )
    write_run_manifest(baseline_path=saved_path, ledger_path=args.ledger)
    print(f"Checked out {snapshot.tag} ({snapshot.sha40})")
    print(f"Baseline passed={result.passed} exit_code={result.exit_code} saved={saved_path}")
    return 0 if result.passed else 1


def _run_verify_ledger(args: argparse.Namespace) -> int:
    result = verify_ledger(args.ledger)
    if result.valid:
        print(
            f"Ledger VALID: {result.entries_checked} entries verified "
            f"(head={result.head_hash[:12]}...)"
        )
        return 0
    print(f"Ledger INVALID at entry {result.entries_checked}: {result.error}")
    return 1


def _is_task_complete(task_dir: Path) -> bool:
    """Return True only when all core validation stages in task_status.json have PASSED."""
    status_file = task_dir / "task_status.json"
    if not status_file.exists():
        return False
    try:
        st = json.loads(status_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return False
    required_passed = (
        "task_generation",
        "test_generation",
        "reference_solution_validation",
        "mutation_testing",
        "quality_checking",
        "harbor_packaging",
        "harbor_nop",
        "harbor_oracle",
    )
    return all(st.get(k) == "PASSED" for k in required_passed)


def _write_task_status(task_dir: Path, status_map: dict[str, str]) -> None:
    task_dir.mkdir(parents=True, exist_ok=True)
    (task_dir / "task_status.json").write_text(
        json.dumps(status_map, indent=2),
        encoding="utf-8",
    )


def run_pipeline(args: argparse.Namespace) -> int:
    """Execute the end-to-end ProofForge pipeline with explicit stage tracking and resume support."""
    val_dir = Path(args.validation_dir)
    tasks_dir = Path(args.tasks_dir)
    ledger_path = Path(args.ledger)
    val_dir.mkdir(parents=True, exist_ok=True)
    tasks_dir.mkdir(parents=True, exist_ok=True)

    pipeline_stages: dict[str, str] = {
        "repository_preparation": "NOT RUN",
        "baseline_testing": "NOT RUN",
        "repository_analysis": "NOT RUN",
        "feature_discovery": "NOT RUN",
        "task_generation": "NOT RUN",
        "test_generation": "NOT RUN",
        "reference_solution_validation": "NOT RUN",
        "mutation_testing": "NOT RUN",
        "quality_checking": "NOT RUN",
        "harbor_packaging": "NOT RUN",
        "harbor_validation": "NOT RUN",
        "evidence_and_reporting": "NOT RUN",
    }

    def _save_pipeline_status() -> None:
        (val_dir / "pipeline_status.json").write_text(
            json.dumps(pipeline_stages, indent=2),
            encoding="utf-8",
        )

    baseline_path = val_dir / "baseline.json"
    manifest_path = Path("run_manifest.json")
    clone_dir = Path(args.clone_dir)
    repo_url = getattr(args, "repo_url", "https://github.com/pallets/click.git")
    ref = getattr(args, "ref", None)
    if args.resume and baseline_path.exists():
        b_data = json.loads(baseline_path.read_text(encoding="utf-8"))
        snap_raw = b_data["snapshot"]
        if snap_raw.get("repo_url", repo_url).rstrip("/") == repo_url.rstrip("/"):
            snapshot = RepoSnapshot(**snap_raw)
            if not Path(snapshot.clone_dir).exists():
                manager = RepositoryManager(repo_url=repo_url, clone_dir=args.clone_dir)
                if not (Path(args.clone_dir) / ".git").exists():
                    manager.clone_and_checkout(ref=snapshot.sha40 or snapshot.tag)
                snapshot = RepoSnapshot(
                    repo_url=snapshot.repo_url,
                    clone_dir=str(args.clone_dir),
                    tag=snapshot.tag,
                    sha40=snapshot.sha40,
                    checked_out_at=snapshot.checked_out_at,
                )
            pipeline_stages["repository_preparation"] = "PASSED"
            pipeline_stages["baseline_testing"] = "PASSED" if b_data.get("baseline", b_data.get("result", {})).get("passed") else "FAILED"
        else:
            manager = RepositoryManager(repo_url=repo_url, clone_dir=args.clone_dir)
            snapshot, result, saved_path = manager.run(tag=args.tag, ref=ref, output_path=baseline_path)
            pipeline_stages["repository_preparation"] = "PASSED"
            pipeline_stages["baseline_testing"] = "PASSED" if result.passed else "FAILED"
            append_entry(
                command=f"python main.py baseline --repo-url {repo_url} --clone-dir {args.clone_dir}",
                exit_code=0 if result.passed else 1,
                key_results={"repo_url": repo_url, "tag": snapshot.tag, "sha40": snapshot.sha40, "passed": result.passed},
                log_path=str(saved_path),
                ledger_path=ledger_path,
            )
            if not result.passed:
                _save_pipeline_status()
                print(f"Baseline failed (exit_code={result.exit_code}). See {saved_path}")
                return 1
    elif args.resume and (clone_dir / ".git").exists() and manifest_path.exists() and not shutil.which("docker"):
        import subprocess

        m_data = json.loads(manifest_path.read_text(encoding="utf-8"))
        sha40 = m_data.get("base_commit") or ""
        if len(sha40) != 40:
            rev = subprocess.run(
                ["git", "-C", str(clone_dir), "rev-parse", "HEAD"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                check=False,
            )
            if rev.returncode == 0:
                sha40 = rev.stdout.strip()
        if len(sha40) == 40:
            snapshot = RepoSnapshot(
                repo_url="https://github.com/pallets/click.git",
                clone_dir=str(clone_dir),
                tag=str(m_data.get("base_tag") or "8.5.1"),
                sha40=sha40,
                checked_out_at=str(m_data.get("updated_at") or ""),
            )
            pipeline_stages["repository_preparation"] = "PASSED"
            pipeline_stages["baseline_testing"] = "BLOCKED"
        else:
            manager = RepositoryManager(clone_dir=args.clone_dir)
            snapshot, result, saved_path = manager.run(tag=args.tag, output_path=baseline_path)
            pipeline_stages["repository_preparation"] = "PASSED"
            pipeline_stages["baseline_testing"] = "PASSED" if result.passed else "FAILED"
            append_entry(
                command=f"python main.py baseline --clone-dir {args.clone_dir}",
                exit_code=0 if result.passed else 1,
                key_results={"tag": snapshot.tag, "sha40": snapshot.sha40, "passed": result.passed},
                log_path=str(saved_path),
                ledger_path=ledger_path,
            )
            if not result.passed:
                _save_pipeline_status()
                print(f"Baseline failed (exit_code={result.exit_code}). See {saved_path}")
                return 1
    else:
        manager = RepositoryManager(repo_url=repo_url, clone_dir=args.clone_dir)
        snapshot, result, saved_path = manager.run(tag=args.tag, ref=ref, output_path=baseline_path)
        pipeline_stages["repository_preparation"] = "PASSED"
        pipeline_stages["baseline_testing"] = "PASSED" if result.passed else "FAILED"
        append_entry(
            command=f"python main.py baseline --clone-dir {args.clone_dir}",
            exit_code=0 if result.passed else 1,
            key_results={"tag": snapshot.tag, "sha40": snapshot.sha40, "passed": result.passed},
            log_path=str(saved_path),
            ledger_path=ledger_path,
        )
        if not result.passed:
            _save_pipeline_status()
            print(f"Baseline failed (exit_code={result.exit_code}). See {saved_path}")
            return 1

    # Stage 2: AST Index + Gap Mining
    gaps_path = val_dir / "gap_evidence.json"
    index = RepositoryAnalyzer(snapshot.clone_dir).analyze()
    pipeline_stages["repository_analysis"] = "PASSED"
    if args.resume and gaps_path.exists():
        evidence = [GapEvidence(**item) for item in json.loads(gaps_path.read_text(encoding="utf-8"))]
    else:
        evidence = GapMiner(index).mine()
        GapMiner.save(evidence, gaps_path)

    # Stage 3: Feature Discovery
    discovery_path = val_dir / "discovery.json"
    if args.resume and discovery_path.exists():
        disc_data = json.loads(discovery_path.read_text(encoding="utf-8"))
        selected = [FeatureCandidate(**item) for item in disc_data["selected"]]
    else:
        discovery_res = FeatureDiscovery(index, evidence).discover(min_candidates=15, select_count=5)
        discovery_res.to_json(discovery_path)
        selected = discovery_res.selected
    pipeline_stages["feature_discovery"] = "PASSED"

    # Stage 4: Spec Compilation
    compiler = SpecCompiler()
    compiled_all = compiler.compile_all(selected)
    indices = [args.task - 1] if args.task is not None else list(range(len(compiled_all)))

    # Stage 5-8: Solution, Tests, Ref Validation, Mutation, Quality, Harbor Packaging & Validation
    llm_client = CachedLLMClient(
        max_cost_usd=args.max_cost_usd,
        skip_cache=args.skip_llm_cache,
    )
    sol_gen = SolutionGenerator(llm_client, repo_dir=snapshot.clone_dir, ledger_path=ledger_path)
    test_gen = TestGenerator(llm_client, repo_dir=snapshot.clone_dir, ledger_path=ledger_path)
    mut_checker = MutationChecker(repo_dir=snapshot.clone_dir, ledger_path=ledger_path)
    qual_checker = QualityChecker(ledger_path=ledger_path)
    harbor_builder = HarborBuilder(base_commit_sha40=snapshot.sha40)
    val_engine = ValidationEngine(ledger_path=ledger_path)

    all_ok = True
    task_stage_records: list[dict[str, str]] = []

    for idx in indices:
        if idx < 0 or idx >= len(compiled_all):
            continue
        compiled = compiled_all[idx]
        task_dir = tasks_dir / f"task_{idx + 1}"
        if args.resume and _is_task_complete(task_dir):
            st_existing = json.loads((task_dir / "task_status.json").read_text(encoding="utf-8"))
            task_stage_records.append(st_existing)
            continue

        prev_status: dict[str, str] = {}
        if args.resume and (task_dir / "task_status.json").exists():
            try:
                prev_status = json.loads((task_dir / "task_status.json").read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                prev_status = {}

        t_status: dict[str, str] = {
            "task_generation": "NOT RUN",
            "test_generation": "NOT RUN",
            "reference_solution_validation": "NOT RUN",
            "mutation_testing": "NOT RUN",
            "quality_checking": "NOT RUN",
            "harbor_packaging": "NOT RUN",
            "harbor_nop": "NOT RUN",
            "harbor_oracle": "NOT RUN",
        }

        # Preserve existing spec/instruction/tests if resuming with on-disk artifacts
        existing_patch_file = task_dir / "solution.patch"
        existing_test_file = task_dir / f"test_{compiled.feature_id.replace('-', '_')}.py"
        if not (args.resume and (task_dir / "spec.json").exists()):
            compiled.save(task_dir)

        # Reference Solution
        patch_diff = ""
        if args.resume and existing_patch_file.exists():
            candidate_patch = existing_patch_file.read_text(encoding="utf-8")
            ok_apply, _ = check_patch_with_git_apply(candidate_patch, Path(snapshot.clone_dir), existing_patch_file)
            if ok_apply:
                patch_diff = candidate_patch
                t_status["task_generation"] = "PASSED"

        if not patch_diff:
            sol_res = sol_gen.generate(compiled.spec, output_dir=task_dir)
            if not sol_res.success:
                t_status["task_generation"] = "FAILED"
                _write_task_status(task_dir, t_status)
                task_stage_records.append(t_status)
                all_ok = False
                continue
            patch_diff = sol_res.patch_diff
            t_status["task_generation"] = "PASSED"

        # Test Generation
        test_code = ""
        if args.resume and existing_test_file.exists():
            test_code = existing_test_file.read_text(encoding="utf-8")
            test_file = existing_test_file
            t_status["test_generation"] = "PASSED"
        else:
            test_res = test_gen.generate(compiled.spec, output_dir=task_dir, patch_diff=patch_diff)
            if not test_res.success:
                t_status["test_generation"] = "FAILED"
                _write_task_status(task_dir, t_status)
                task_stage_records.append(t_status)
                all_ok = False
                continue
            test_code = test_res.test_code
            test_file = Path(test_res.test_path)
            t_status["test_generation"] = "PASSED"

        # Reference Solution Validation (fail before patch, pass after patch)
        ref_val_path = val_dir / f"{compiled.feature_id}_ref_validation.json"
        if args.resume and prev_status.get("reference_solution_validation") == "PASSED" and ref_val_path.exists():
            ref_ok = True
            t_status["reference_solution_validation"] = "PASSED"
        else:
            before_ok, before_out = run_tests_in_temp_copy(Path(snapshot.clone_dir), test_file, None)
            after_ok, after_out = run_tests_in_temp_copy(Path(snapshot.clone_dir), test_file, patch_diff)
            ref_ok = (not before_ok) and after_ok
            t_status["reference_solution_validation"] = "PASSED" if ref_ok else "FAILED"
            ref_val_path.write_text(
                json.dumps(
                    {
                        "feature_id": compiled.feature_id,
                        "task_id": task_dir.name,
                        "before_passed": before_ok,
                        "after_passed": after_ok,
                        "status": t_status["reference_solution_validation"],
                        "before_output": before_out[-2000:],
                        "after_output": after_out[-2000:],
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            append_entry(
                command=f"reference_solution_validation:{compiled.feature_id}",
                exit_code=0 if ref_ok else 1,
                key_results={
                    "task_id": task_dir.name,
                    "feature_id": compiled.feature_id,
                    "before_passed": before_ok,
                    "after_passed": after_ok,
                    "status": t_status["reference_solution_validation"],
                },
                log_path=str(ref_val_path),
                ledger_path=ledger_path,
            )

        # Mutation Testing
        mut_path = val_dir / f"{compiled.feature_id}_mutation.json"
        mut_passed = False
        if args.resume and prev_status.get("mutation_testing") == "PASSED" and mut_path.exists():
            mut_passed = True
            t_status["mutation_testing"] = "PASSED"
            strengthened_tests = test_code
            mut_report = None
        else:
            mutant_patches = generate_mutant_patches(patch_diff, compiled.mutants)
            mut_report, strengthened_tests = mut_checker.check(
                compiled.spec,
                oracle_patch_diff=patch_diff,
                mutant_patches=mutant_patches,
                mutants=compiled.mutants,
                test_code=test_code,
                output_path=mut_path,
            )
            mut_passed = mut_report.passed
            t_status["mutation_testing"] = "PASSED" if mut_passed else "FAILED"

        # Quality Checking
        qual_path = val_dir / f"{compiled.feature_id}_quality.json"
        qual_passed = False
        if args.resume and prev_status.get("quality_checking") == "PASSED" and qual_path.exists():
            qual_passed = True
            t_status["quality_checking"] = "PASSED"
        else:
            inst_text = (task_dir / "instruction.md").read_text(encoding="utf-8") if (task_dir / "instruction.md").exists() else compiled.instruction_md
            qual_report = qual_checker.check(
                compiled.spec,
                instruction_md=inst_text,
                test_code=strengthened_tests,
                patch_diff=patch_diff,
                mutation_report=mut_report,
                output_path=qual_path,
            )
            qual_passed = qual_report.passed
            t_status["quality_checking"] = "PASSED" if qual_passed else "FAILED"

        # Harbor Packaging
        pkg_path = val_dir / f"{task_dir.name}_harbor_pkg.json"
        pkg_res = harbor_builder.build_package(
            task_dir,
            output_path=pkg_path,
        )
        t_status["harbor_packaging"] = "PASSED" if pkg_res.structurally_valid else "FAILED"

        # Harbor Validation (NOP & Oracle)
        nop_res, ora_res = val_engine.validate_task(task_dir=task_dir, out_dir=val_dir)
        t_status["harbor_nop"] = nop_res.status
        t_status["harbor_oracle"] = ora_res.status

        _write_task_status(task_dir, t_status)
        task_stage_records.append(t_status)

        if not (ref_ok and mut_passed and qual_passed and pkg_res.structurally_valid):
            all_ok = False

    def _agg(key: str) -> str:
        vals = [r.get(key, "NOT RUN") for r in task_stage_records]
        if not vals:
            return "NOT RUN"
        if any(v == "FAILED" for v in vals):
            return "FAILED"
        if all(v == "PASSED" for v in vals):
            return "PASSED"
        if any(v == "BLOCKED" for v in vals):
            return "BLOCKED"
        return "NOT RUN"

    pipeline_stages["task_generation"] = _agg("task_generation")
    pipeline_stages["test_generation"] = _agg("test_generation")
    pipeline_stages["reference_solution_validation"] = _agg("reference_solution_validation")
    pipeline_stages["mutation_testing"] = _agg("mutation_testing")
    pipeline_stages["quality_checking"] = _agg("quality_checking")
    pipeline_stages["harbor_packaging"] = _agg("harbor_packaging")
    nop_agg = _agg("harbor_nop")
    ora_agg = _agg("harbor_oracle")
    if "FAILED" in (nop_agg, ora_agg):
        pipeline_stages["harbor_validation"] = "FAILED"
    elif "BLOCKED" in (nop_agg, ora_agg):
        pipeline_stages["harbor_validation"] = "BLOCKED"
    elif nop_agg == "PASSED" and ora_agg == "PASSED":
        pipeline_stages["harbor_validation"] = "PASSED"

    # Stage 8: Reports & Manifest
    ReportGenerator(
        ledger_path=ledger_path,
        tasks_dir=tasks_dir,
        validation_dir=val_dir,
    ).write_all()
    write_run_manifest(baseline_path=baseline_path, ledger_path=ledger_path)

    ver = verify_ledger(ledger_path)
    pipeline_stages["evidence_and_reporting"] = "PASSED" if ver.valid else "FAILED"
    _save_pipeline_status()
    if not ver.valid:
        print(f"Ledger verification failed: {ver.error}")
        return 1

    return 0 if all_ok else 1


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.subcommand == "verify-ledger":
        return _run_verify_ledger(args)
    if args.subcommand == "baseline":
        return _run_baseline(args)
    if args.subcommand == "run" or args.resume or args.task is not None or args.skip_llm_cache:
        return run_pipeline(args)

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
