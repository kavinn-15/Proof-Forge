"""Stage 2b: Mine feature-gap evidence with provenance from RepoIndex and source files."""

from __future__ import annotations

import ast
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from src.repository_analyzer import ClassInfo, ModuleInfo, RepoIndex

TODO_FIXME_RE = re.compile(r"#\s*(TODO|FIXME)\b[:\s-]*(.*)", re.IGNORECASE)
NOT_SUPPORTED_RE = re.compile(r"\b(not\s+(?:yet\s+)?supported|unsupported)\b", re.IGNORECASE)
SKIP_XFAIL_DECORATOR_RE = re.compile(r"(?:^|\.)(?:pytest\.mark\.)?(skip|skipif|xfail)\b")


@dataclass(frozen=True)
class GapEvidence:
    """Single piece of mined repository evidence with mandatory provenance."""

    evidence_id: str
    evidence_type: str
    file_line: str
    symbol: str
    reason: str
    snippet: str = ""
    why_missing: str = ""
    inheritance_analysis: str = ""
    confidence: float = 0.75


class GapMiner:
    """Extracts structured gap evidence from a RepoIndex and its underlying Python files."""

    def __init__(self, index: RepoIndex) -> None:
        self.index = index
        self.root_dir = Path(index.root_dir)

    def _mine_sibling_asymmetries(self) -> list[GapEvidence]:
        evidence: list[GapEvidence] = []
        groups = self.index.sibling_class_groups()
        for base_name, siblings in sorted(groups.items()):
            method_sets: dict[str, set[str]] = {}
            effective_maps: dict[str, dict[str, tuple[str, object]]] = {}
            init_params: dict[str, set[str]] = {}
            init_forwarding: set[str] = set()

            for rel_path, cls in siblings:
                key = f"{rel_path}:{cls.name}"
                effective = self.index.resolve_effective_methods(cls.name)
                effective_maps[key] = effective
                public_methods = {
                    name
                    for name in effective
                    if not (name.startswith("__") and name.endswith("__"))
                }
                method_sets[key] = public_methods

                init_entry = effective.get("__init__")
                if init_entry is not None:
                    _owner, init_m = init_entry
                    if any(p.startswith("*") for p in init_m.params):
                        init_forwarding.add(key)
                    init_params[key] = {
                        p for p in init_m.params if p not in {"self", "cls", "*args", "**kwargs"}
                    }

            all_methods = set().union(*method_sets.values()) if method_sets else set()
            for rel_path, cls in siblings:
                key = f"{rel_path}:{cls.name}"
                missing_methods = sorted(all_methods - method_sets[key])
                if missing_methods and len(method_sets) > 1:
                    sample = ", ".join(missing_methods[:4])
                    mro_names = [c.name for _r, c in self.index.resolve_mro_classes(cls.name)]
                    evidence.append(
                        GapEvidence(
                            evidence_id=f"asym-method-{cls.name}-{cls.lineno}",
                            evidence_type="sibling_asymmetry",
                            file_line=f"{rel_path}:{cls.lineno}",
                            symbol=cls.name,
                            reason=(
                                f"Sibling class `{cls.name}` (base `{base_name}`) lacks method(s) "
                                f"present on sibling subclasses: {sample}."
                            ),
                            snippet=f"class {cls.name}({base_name})",
                            why_missing=f"Neither `{cls.name}` nor its resolved ancestors define {sample}.",
                            inheritance_analysis=f"Resolved MRO: {' -> '.join(mro_names) or cls.name}.",
                            confidence=0.72,
                        )
                    )

            # Check signature compatibility for overridden methods against base class
            for rel_path, cls in siblings:
                key = f"{rel_path}:{cls.name}"
                base_effective = self.index.resolve_effective_methods(base_name)
                for m in cls.methods:
                    if m.name.startswith("__") and m.name.endswith("__"):
                        continue
                    base_entry = base_effective.get(m.name)
                    if not base_entry:
                        continue
                    _bowner, bm = base_entry
                    if any(p.startswith("*") for p in m.params):
                        continue
                    base_req = {p for p in bm.params if p not in {"self", "cls"} and not p.startswith("*")}
                    sub_params = {p for p in m.params if p not in {"self", "cls"}}
                    dropped = sorted(base_req - sub_params)
                    if dropped:
                        evidence.append(
                            GapEvidence(
                                evidence_id=f"sig-mismatch-{cls.name}-{m.name}-{m.lineno}",
                                evidence_type="sibling_asymmetry",
                                file_line=f"{rel_path}:{m.lineno}",
                                symbol=f"{cls.name}.{m.name}",
                                reason=(
                                    f"Override `{cls.name}.{m.name}` drops base parameter(s) "
                                    f"{', '.join(dropped)} from `{base_name}.{m.name}`."
                                ),
                                snippet=f"def {m.name}({', '.join(m.params)})",
                                why_missing=f"Incompatible override signature missing {', '.join(dropped)}.",
                                inheritance_analysis=f"Overrides `{base_name}.{m.name}({', '.join(bm.params)})`.",
                                confidence=0.80,
                            )
                        )

            if len(init_params) > 1:
                all_init = set().union(*init_params.values())
                for rel_path, cls in siblings:
                    key = f"{rel_path}:{cls.name}"
                    if key not in init_params or key in init_forwarding:
                        continue
                    missing_params = sorted(all_init - init_params[key])
                    if missing_params:
                        init_m = next((m for m in cls.methods if m.name == "__init__"), None)
                        if init_m is None:
                            continue
                        sample = ", ".join(missing_params[:4])
                        evidence.append(
                            GapEvidence(
                                evidence_id=f"asym-param-{cls.name}-{init_m.lineno}",
                                evidence_type="sibling_asymmetry",
                                file_line=f"{rel_path}:{init_m.lineno}",
                                symbol=f"{cls.name}.__init__",
                                reason=(
                                    f"`{cls.name}.__init__` (base `{base_name}`) is missing parameter(s) "
                                    f"supported by sibling classes: {sample}."
                                ),
                                snippet=f"def __init__({', '.join(init_m.params)})",
                                why_missing=f"`__init__` does not accept or forward {sample}.",
                                inheritance_analysis=f"Direct `__init__` on `{cls.name}` without `*args`/`**kwargs` forwarding.",
                                confidence=0.70,
                            )
                        )
        return evidence

    def _mine_not_implemented_and_skips_ast(self, mod: ModuleInfo) -> list[GapEvidence]:
        file_path = self.root_dir / mod.rel_path
        if not file_path.exists():
            return []
        source = file_path.read_text(encoding="utf-8", errors="replace")
        try:
            tree = ast.parse(source, filename=str(file_path))
        except SyntaxError:
            return []

        evidence: list[GapEvidence] = []
        lines = source.splitlines()

        for node in ast.walk(tree):
            if isinstance(node, ast.Raise) and node.exc is not None:
                exc_str = ast.unparse(node.exc)
                if "NotImplementedError" in exc_str:
                    snippet = lines[node.lineno - 1].strip() if 0 < node.lineno <= len(lines) else exc_str
                    evidence.append(
                        GapEvidence(
                            evidence_id=f"nie-{mod.module_name}-{node.lineno}",
                            evidence_type="not_implemented",
                            file_line=f"{mod.rel_path}:{node.lineno}",
                            symbol=mod.module_name,
                            reason=f"Raises `NotImplementedError` ({exc_str}).",
                            snippet=snippet,
                        )
                    )
            elif isinstance(node, ast.Call):
                call_str = ast.unparse(node.func)
                if call_str in {"pytest.skip", "pytest.xfail"} or call_str.endswith((".skip", ".xfail")):
                    snippet = lines[node.lineno - 1].strip() if 0 < node.lineno <= len(lines) else call_str
                    evidence.append(
                        GapEvidence(
                            evidence_id=f"skipcall-{mod.module_name}-{node.lineno}",
                            evidence_type="skipped_or_xfail_test",
                            file_line=f"{mod.rel_path}:{node.lineno}",
                            symbol=mod.module_name,
                            reason=f"Test calls `{call_str}` indicating skipped or expected-failure behavior.",
                            snippet=snippet,
                        )
                    )

        for fn in mod.functions:
            evidence.extend(self._check_function_decorators_and_doc(mod, fn))
        for cls in mod.classes:
            evidence.extend(self._check_class_doc(mod, cls))
            for m in cls.methods:
                evidence.extend(self._check_function_decorators_and_doc(mod, m))

        if mod.docstring and NOT_SUPPORTED_RE.search(mod.docstring):
            evidence.append(
                GapEvidence(
                    evidence_id=f"doc-mod-{mod.module_name}-1",
                    evidence_type="not_supported_docstring",
                    file_line=f"{mod.rel_path}:1",
                    symbol=mod.module_name,
                    reason="Module docstring explicitly notes unsupported behavior.",
                    snippet=mod.docstring.splitlines()[0][:120],
                )
            )
        return evidence

    def _check_class_doc(self, mod: ModuleInfo, cls: ClassInfo) -> list[GapEvidence]:
        if cls.docstring and NOT_SUPPORTED_RE.search(cls.docstring):
            return [
                GapEvidence(
                    evidence_id=f"doc-cls-{cls.name}-{cls.lineno}",
                    evidence_type="not_supported_docstring",
                    file_line=f"{mod.rel_path}:{cls.lineno}",
                    symbol=cls.name,
                    reason=f"Docstring of `{cls.name}` mentions 'not supported' / 'unsupported'.",
                    snippet=cls.docstring.splitlines()[0][:120],
                )
            ]
        return []

    def _check_function_decorators_and_doc(self, mod: ModuleInfo, fn) -> list[GapEvidence]:
        items: list[GapEvidence] = []
        for dec in fn.decorators:
            if SKIP_XFAIL_DECORATOR_RE.search(dec):
                items.append(
                    GapEvidence(
                        evidence_id=f"skipdec-{fn.qualname}-{fn.lineno}",
                        evidence_type="skipped_or_xfail_test",
                        file_line=f"{mod.rel_path}:{fn.lineno}",
                        symbol=fn.qualname,
                        reason=f"Test `{fn.qualname}` is decorated with `{dec}`.",
                        snippet=f"@{dec}",
                    )
                )
        if fn.docstring and NOT_SUPPORTED_RE.search(fn.docstring):
            items.append(
                GapEvidence(
                    evidence_id=f"doc-fn-{fn.qualname}-{fn.lineno}",
                    evidence_type="not_supported_docstring",
                    file_line=f"{mod.rel_path}:{fn.lineno}",
                    symbol=fn.qualname,
                    reason=f"Docstring of `{fn.qualname}` mentions 'not supported' / 'unsupported'.",
                    snippet=fn.docstring.splitlines()[0][:120],
                )
            )
        return items

    def _mine_todo_fixme_comments(self, mod: ModuleInfo) -> list[GapEvidence]:
        file_path = self.root_dir / mod.rel_path
        if not file_path.exists():
            return []
        evidence: list[GapEvidence] = []
        for lineno, line in enumerate(
            file_path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1
        ):
            match = TODO_FIXME_RE.search(line)
            if match:
                tag = match.group(1).upper()
                detail = match.group(2).strip()
                evidence.append(
                    GapEvidence(
                        evidence_id=f"comment-{tag.lower()}-{mod.module_name}-{lineno}",
                        evidence_type="todo_fixme",
                        file_line=f"{mod.rel_path}:{lineno}",
                        symbol=mod.module_name,
                        reason=f"Found `{tag}` comment: {detail or line.strip()}",
                        snippet=line.strip()[:120],
                    )
                )
        return evidence

    def mine(self) -> list[GapEvidence]:
        """Run all gap-mining strategies and return deduplicated evidence with provenance."""
        raw: list[GapEvidence] = []
        raw.extend(self._mine_sibling_asymmetries())
        for mod in self.index.modules:
            raw.extend(self._mine_not_implemented_and_skips_ast(mod))
            raw.extend(self._mine_todo_fixme_comments(mod))

        seen: set[tuple[str, str, str]] = set()
        deduped: list[GapEvidence] = []
        for item in raw:
            key = (item.evidence_type, item.file_line, item.symbol)
            if key not in seen:
                seen.add(key)
                deduped.append(item)
        return deduped

    @staticmethod
    def save(evidence: list[GapEvidence], output_path: Path | str) -> Path:
        """Save mined gap evidence to a JSON file."""
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps([asdict(item) for item in evidence], indent=2),
            encoding="utf-8",
        )
        return target
