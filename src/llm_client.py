"""Shared LLM role client with Pydantic validation, prompt-hash caching, and cost cap."""

from __future__ import annotations

import hashlib
import json
import os
from enum import Enum
from pathlib import Path
from typing import Any, Callable, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T", bound=BaseModel)


class LLMRole(str, Enum):
    """Named LLM roles in the ProofForge generation pipeline."""

    PROPOSER = "Proposer"
    SPEC_WRITER = "Spec Writer"
    SOLUTION_ENGINEER = "Solution Engineer"
    TEST_ENGINEER = "Test Engineer"
    CRITIC = "Critic"


class ProposerOutput(BaseModel):
    """Pydantic-validated output for the Proposer role."""

    feature_id: str
    rationale: str
    target_modules: list[str] = Field(min_length=1)
    approach_summary: str


class SpecWriterOutput(BaseModel):
    """Pydantic-validated output for the Spec Writer role."""

    feature_id: str
    requirement_ids: list[str] = Field(min_length=1)
    spec_summary: str
    edge_cases: list[str] = Field(default_factory=list)


class SolutionEngineerOutput(BaseModel):
    """Pydantic-validated output for the Solution Engineer role."""

    feature_id: str
    patch_diff: str = Field(min_length=1)
    modified_files: list[str] = Field(min_length=1)
    summary: str


class TestEngineerOutput(BaseModel):
    """Pydantic-validated output for the Test Engineer role."""

    feature_id: str
    test_filename: str
    test_code: str = Field(min_length=1)
    covered_requirements: list[str] = Field(min_length=1)


class CriticOutput(BaseModel):
    """Pydantic-validated output for the Critic role."""

    approved: bool
    issues: list[str] = Field(default_factory=list)
    feedback: str = ""


class CostCapExceededError(RuntimeError):
    """Raised when cumulative LLM spend reaches or exceeds the configured cap."""


def compute_prompt_hash(role: LLMRole, model: str, system_prompt: str, user_prompt: str) -> str:
    """Compute a deterministic SHA-256 cache key for an LLM call."""
    payload = json.dumps(
        {
            "role": role.value,
            "model": model,
            "system_prompt": system_prompt,
            "user_prompt": user_prompt,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _default_provider_call(
    role: LLMRole,
    model: str,
    system_prompt: str,
    user_prompt: str,
    schema: type[BaseModel],
) -> tuple[str, float]:
    """Call OpenAI or Google Gemini using env credentials, returning (json_text, cost_usd)."""
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip() or os.getenv("GOOGLE_API_KEY", "").strip()

    if openai_key:
        from openai import OpenAI

        client = OpenAI(api_key=openai_key)
        resp = client.chat.completions.create(
            model=model or "gpt-4o-mini",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            response_format={"type": "json_object"},
            temperature=0.2,
        )
        text = resp.choices[0].message.content or "{}"
        usage = getattr(resp, "usage", None)
        tokens = (getattr(usage, "prompt_tokens", 0) + getattr(usage, "completion_tokens", 0)) if usage else 500
        return text, round(tokens * 0.000002, 6)

    if gemini_key:
        from google import genai

        client = genai.Client(api_key=gemini_key)
        resp = client.models.generate_content(
            model=model or "gemini-2.5-flash",
            contents=f"{system_prompt}\n\n{user_prompt}\n\nRespond with JSON matching schema: {schema.model_json_schema()}",
        )
        text = resp.text or "{}"
        return text, 0.001

    raise RuntimeError(
        f"No LLM API key configured for role {role.value}. Set OPENAI_API_KEY or GEMINI_API_KEY in .env."
    )


ProviderFn = Callable[[LLMRole, str, str, str, type[BaseModel]], tuple[str, float]]


class CachedLLMClient:
    """Role-aware LLM client with Pydantic validation, prompt-hash caching, and a cost cap."""

    def __init__(
        self,
        *,
        model: str = "",
        cache_dir: Path | str = Path(".cache") / "llm",
        max_cost_usd: float = 1.0,
        skip_cache: bool = False,
        provider_fn: ProviderFn | None = None,
    ) -> None:
        self.model = model or os.getenv("PROOFFORGE_MODEL", "").strip() or "default"
        self.cache_dir = Path(cache_dir)
        self.max_cost_usd = max_cost_usd
        self.skip_cache = skip_cache
        self.provider_fn = provider_fn or _default_provider_call
        self.total_cost_usd: float = 0.0
        self.cache_hits: int = 0
        self.cache_misses: int = 0

    def call_role(
        self,
        *,
        role: LLMRole,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
    ) -> tuple[T, str, bool]:
        """Invoke an LLM role (or load from prompt-hash cache) and validate via Pydantic.

        Returns (validated_model, prompt_hash, cache_hit).
        """
        prompt_hash = compute_prompt_hash(role, self.model, system_prompt, user_prompt)
        cache_file = self.cache_dir / f"{prompt_hash}.json"

        if not self.skip_cache and cache_file.exists():
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            self.cache_hits += 1
            validated = response_model.model_validate(cached["response"])
            return validated, prompt_hash, True

        if self.total_cost_usd >= self.max_cost_usd:
            raise CostCapExceededError(
                f"LLM cost cap reached (${self.total_cost_usd:.4f} >= ${self.max_cost_usd:.4f})."
            )

        raw_text, call_cost = self.provider_fn(
            role,
            self.model,
            system_prompt,
            user_prompt,
            response_model,
        )
        self.total_cost_usd = round(self.total_cost_usd + max(0.0, call_cost), 6)
        self.cache_misses += 1

        # Strip optional markdown code fences if a provider wrapped JSON
        cleaned = raw_text.strip()
        if cleaned.startswith("```"):
            lines = cleaned.splitlines()
            if len(lines) >= 3:
                cleaned = "\n".join(lines[1:-1]).strip()

        validated = response_model.model_validate_json(cleaned)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(
            json.dumps(
                {
                    "prompt_hash": prompt_hash,
                    "role": role.value,
                    "model": self.model,
                    "cost_usd": call_cost,
                    "response": validated.model_dump(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return validated, prompt_hash, False
