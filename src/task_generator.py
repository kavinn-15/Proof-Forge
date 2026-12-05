"""Stage 5/6/7 orchestrator: builds a complete validated task package from a FeatureSpec."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from src.mutation_checker import (
    MutationCheckReport,
    MutationChecker,
    generate_mutant_patches,
)
from src.quality_checker import QualityChecker, QualityReport
from src.solution_generator import SolutionGenerationResult, SolutionGenerator
from src.spec_compiler import CompiledArtifacts
from src.test_generator import TestGenerationResult, TestGenerator


@dataclass(frozen=True)
class TaskPackageResult:
    """Complete result of generating and checking one task package."""

    task_id: str
    feature_id: str
    task_dir: Path
    success: bool
    solution: SolutionGenerationResult
    tests: TestGenerationResult | None = None
    mutation: MutationCheckReport | None = None
    quality: QualityReport | None = None
    error: str | None = None


class TaskGenerator:
    """Coordinates solution, test, mutant-patch, mutation, and quality stages for one task."""

    def __init__(
        self,
        *,
        solution_generator: SolutionGenerator,
        test_generator: TestGenerator,
        mutation_checker: MutationChecker,
        quality_checker: QualityChecker,
    ) -> None:
        self.solution_generator = solution_generator
        self.test_generator = test_generator
        self.mutation_checker = mutation_checker
        self.quality_checker = quality_checker

    def build_task(
        self,
        *,
        task_id: str,
        compiled: CompiledArtifacts,
        task_dir: Path | str,
        validation_dir: Path | str,
    ) -> TaskPackageResult:
        t_dir = Path(task_dir)
        v_dir = Path(validation_dir)
        compiled.save(t_dir)

        sol_res = self.solution_generator.generate(compiled.spec, output_dir=t_dir)
        if not sol_res.success:
            return TaskPackageResult(
                task_id=task_id,
                feature_id=compiled.feature_id,
                task_dir=t_dir,
                success=False,
                solution=sol_res,
                error=sol_res.error,
            )

        test_res = self.test_generator.generate(
            compiled.spec,
            output_dir=t_dir,
            patch_diff=sol_res.patch_diff,
        )
        if not test_res.success:
            return TaskPackageResult(
                task_id=task_id,
                feature_id=compiled.feature_id,
                task_dir=t_dir,
                success=False,
                solution=sol_res,
                tests=test_res,
                error=test_res.error,
            )

        mutant_patches = generate_mutant_patches(sol_res.patch_diff, compiled.mutants)
        mut_report, strengthened_tests = self.mutation_checker.check(
            compiled.spec,
            oracle_patch_diff=sol_res.patch_diff,
            mutant_patches=mutant_patches,
            mutants=compiled.mutants,
            test_code=test_res.test_code,
            output_path=v_dir / f"{compiled.feature_id}_mutation.json",
        )
        qual_report = self.quality_checker.check(
            compiled.spec,
            instruction_md=compiled.instruction_md,
            test_code=strengthened_tests,
            patch_diff=sol_res.patch_diff,
            mutation_report=mut_report,
            output_path=v_dir / f"{compiled.feature_id}_quality.json",
        )

        ok = mut_report.passed and qual_report.passed
        return TaskPackageResult(
            task_id=task_id,
            feature_id=compiled.feature_id,
            task_dir=t_dir,
            success=ok,
            solution=sol_res,
            tests=test_res,
            mutation=mut_report,
            quality=qual_report,
            error=None if ok else "; ".join(qual_report.issues) or "Mutation or quality gate failed.",
        )
