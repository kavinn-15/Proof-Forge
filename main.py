"""ProofForge CLI entry point wiring all pipeline stages."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from dotenv import load_dotenv

from src.feature_discovery import FeatureCandidate, FeatureDiscovery
from src.gap_miner import GapEvidence, GapMiner
from src.ledger import append_entry, verify_ledger, write_run_manifest
from src.llm_client import CachedLLMClient
from src.mutation_checker import MutationChecker, generate_mutant_patches
from src.quality_checker import QualityChecker
from src.report_generator import ReportGenerator
from src.repository_analyzer import RepositoryAnalyzer
from src.repository_manager import RepoSnapshot, RepositoryManager
from src.solution_generator import SolutionGenerator
from src.spec_compiler import SpecCompiler
from src.test_generator import TestGenerator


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
        "--tag",
        default=None,
        help="Stable release tag of pallets/click to check out (defaults to latest stable tag).",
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
    manager = RepositoryManager(clone_dir=args.clone_dir)
    snapshot, result, saved_path = manager.run(
        tag=args.tag,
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


def run_pipeline(args: argparse.Namespace) -> int:
    """Execute the end-to-end ProofForge pipeline with resume, task filtering, and cache control."""
    val_dir = Path(args.validation_dir)
    tasks_dir = Path(args.tasks_dir)
    ledger_path = Path(args.ledger)
    val_dir.mkdir(parents=True, exist_ok=True)
    tasks_dir.mkdir(parents=True, exist_ok=True)

    baseline_path = val_dir / "baseline.json"
    if args.resume and baseline_path.exists():
        b_data = json.loads(baseline_path.read_text(encoding="utf-8"))
        snapshot = RepoSnapshot(**b_data["snapshot"])
    else:
        manager = RepositoryManager(clone_dir=args.clone_dir)
        snapshot, result, saved_path = manager.run(tag=args.tag, output_path=baseline_path)
        append_entry(
            command=f"python main.py baseline --clone-dir {args.clone_dir}",
            exit_code=0 if result.passed else 1,
            key_results={"tag": snapshot.tag, "sha40": snapshot.sha40, "passed": result.passed},
            log_path=str(saved_path),
            ledger_path=ledger_path,
        )
        if not result.passed:
            print(f"Baseline failed (exit_code={result.exit_code}). See {saved_path}")
            return 1

    # Stage 2: AST Index + Gap Mining
    gaps_path = val_dir / "gap_evidence.json"
    index = RepositoryAnalyzer(snapshot.clone_dir).analyze()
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

    # Stage 4: Spec Compilation
    compiler = SpecCompiler()
    compiled_all = compiler.compile_all(selected)
    indices = [args.task - 1] if args.task is not None else list(range(len(compiled_all)))

    # Stage 5-7: Solution, Tests, Mutation, Quality
    llm_client = CachedLLMClient(
        max_cost_usd=args.max_cost_usd,
        skip_cache=args.skip_llm_cache,
    )
    sol_gen = SolutionGenerator(llm_client, repo_dir=snapshot.clone_dir, ledger_path=ledger_path)
    test_gen = TestGenerator(llm_client, repo_dir=snapshot.clone_dir, ledger_path=ledger_path)
    mut_checker = MutationChecker(repo_dir=snapshot.clone_dir, ledger_path=ledger_path)
    qual_checker = QualityChecker(ledger_path=ledger_path)

    all_ok = True
    for idx in indices:
        if idx < 0 or idx >= len(compiled_all):
            continue
        compiled = compiled_all[idx]
        task_dir = tasks_dir / f"task_{idx + 1}"
        if args.resume and (task_dir / "PASSPORT.md").exists():
            continue

        compiled.save(task_dir)
        sol_res = sol_gen.generate(compiled.spec, output_dir=task_dir)
        if not sol_res.success:
            all_ok = False
            continue

        test_res = test_gen.generate(compiled.spec, output_dir=task_dir, patch_diff=sol_res.patch_diff)
        if not test_res.success:
            all_ok = False
            continue

        mutant_patches = generate_mutant_patches(sol_res.patch_diff, compiled.mutants)
        mut_report, strengthened_tests = mut_checker.check(
            compiled.spec,
            oracle_patch_diff=sol_res.patch_diff,
            mutant_patches=mutant_patches,
            mutants=compiled.mutants,
            test_code=test_res.test_code,
            output_path=val_dir / f"{compiled.feature_id}_mutation.json",
        )
        qual_report = qual_checker.check(
            compiled.spec,
            instruction_md=compiled.instruction_md,
            test_code=strengthened_tests,
            patch_diff=sol_res.patch_diff,
            mutation_report=mut_report,
            output_path=val_dir / f"{compiled.feature_id}_quality.json",
        )
        if not (mut_report.passed and qual_report.passed):
            all_ok = False

    # Stage 8: Reports & Manifest
    ReportGenerator(
        ledger_path=ledger_path,
        tasks_dir=tasks_dir,
        validation_dir=val_dir,
    ).write_all()
    write_run_manifest(baseline_path=baseline_path, ledger_path=ledger_path)

    ver = verify_ledger(ledger_path)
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
