"""Stage 2a: AST index of Python modules, classes, and functions."""

from __future__ import annotations

import ast
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class FunctionInfo:
    """AST metadata for a module-level function or class method."""

    name: str
    qualname: str
    lineno: int
    end_lineno: int
    params: list[str]
    is_async: bool
    decorators: list[str]
    docstring: str | None


@dataclass(frozen=True)
class ClassInfo:
    """AST metadata for a class definition."""

    name: str
    lineno: int
    end_lineno: int
    bases: list[str]
    decorators: list[str]
    docstring: str | None
    methods: list[FunctionInfo] = field(default_factory=list)


@dataclass(frozen=True)
class ModuleInfo:
    """AST metadata for a single Python module."""

    module_name: str
    rel_path: str
    docstring: str | None
    imports: list[str]
    classes: list[ClassInfo] = field(default_factory=list)
    functions: list[FunctionInfo] = field(default_factory=list)


@dataclass(frozen=True)
class RepoIndex:
    """Complete AST index of a Python repository."""

    root_dir: str
    modules: list[ModuleInfo] = field(default_factory=list)

    def all_symbol_names(self) -> set[str]:
        """Return all class, function, and method names in the index."""
        names: set[str] = set()
        for mod in self.modules:
            for fn in mod.functions:
                names.add(fn.name)
            for cls in mod.classes:
                names.add(cls.name)
                for m in cls.methods:
                    names.add(m.name)
                    names.add(f"{cls.name}.{m.name}")
        return names

    def all_param_names(self) -> set[str]:
        """Return all parameter names across all functions and methods."""
        params: set[str] = set()
        for mod in self.modules:
            for fn in mod.functions:
                params.update(fn.params)
            for cls in mod.classes:
                for m in cls.methods:
                    params.update(m.params)
        return params

    def sibling_class_groups(self) -> dict[str, list[tuple[str, ClassInfo]]]:
        """Group classes by each base class name when >= 2 classes share that base."""
        by_base: dict[str, list[tuple[str, ClassInfo]]] = {}
        for mod in self.modules:
            for cls in mod.classes:
                for base in cls.bases:
                    by_base.setdefault(base, []).append((mod.rel_path, cls))
        return {base: items for base, items in by_base.items() if len(items) >= 2}

    def class_lookup(self) -> dict[str, tuple[str, ClassInfo]]:
        """Map class name (and module.ClassName) to (rel_path, ClassInfo)."""
        lookup: dict[str, tuple[str, ClassInfo]] = {}
        for mod in self.modules:
            for cls in mod.classes:
                lookup.setdefault(cls.name, (mod.rel_path, cls))
                lookup[f"{mod.module_name}.{cls.name}"] = (mod.rel_path, cls)
        return lookup

    def resolve_mro_classes(self, class_name: str) -> list[tuple[str, ClassInfo]]:
        """Return class and its resolved ancestor ClassInfo objects in C3-like left-to-right order."""
        lookup = self.class_lookup()
        visited: set[str] = set()
        chain: list[tuple[str, ClassInfo]] = []

        def _visit(name: str) -> None:
            short = name.split(".")[-1]
            entry = lookup.get(name) or lookup.get(short)
            if not entry or entry[1].name in visited:
                return
            visited.add(entry[1].name)
            chain.append(entry)
            for base in entry[1].bases:
                _visit(base)

        _visit(class_name)
        return chain

    def resolve_effective_methods(self, class_name: str) -> dict[str, tuple[str, FunctionInfo]]:
        """Return effective public/dunder methods on class_name, including inherited ones."""
        effective: dict[str, tuple[str, FunctionInfo]] = {}
        for _rel, cls in self.resolve_mro_classes(class_name):
            for method in cls.methods:
                if method.name not in effective:
                    effective[method.name] = (cls.name, method)
        return effective

    def to_json(self, output_path: Path | str) -> Path:
        """Persist the AST index to a JSON file."""
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        return target


def _unparse_node(node: ast.AST) -> str:
    try:
        return ast.unparse(node)
    except Exception:
        return type(node).__name__


def _extract_params(args: ast.arguments) -> list[str]:
    names: list[str] = []
    for arg in args.posonlyargs:
        names.append(arg.arg)
    for arg in args.args:
        names.append(arg.arg)
    if args.vararg:
        names.append(f"*{args.vararg.arg}")
    for arg in args.kwonlyargs:
        names.append(arg.arg)
    if args.kwarg:
        names.append(f"**{args.kwarg.arg}")
    return names


def _extract_function(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    *,
    prefix: str = "",
) -> FunctionInfo:
    qualname = f"{prefix}.{node.name}" if prefix else node.name
    return FunctionInfo(
        name=node.name,
        qualname=qualname,
        lineno=node.lineno,
        end_lineno=node.end_lineno or node.lineno,
        params=_extract_params(node.args),
        is_async=isinstance(node, ast.AsyncFunctionDef),
        decorators=[_unparse_node(d) for d in node.decorator_list],
        docstring=ast.get_docstring(node),
    )


def _extract_imports(tree: ast.Module) -> list[str]:
    imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.append(node.module)
    return sorted(set(imports))


def _path_to_module_name(rel_path: Path) -> str:
    parts = list(rel_path.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) if parts else "__init__"


class RepositoryAnalyzer:
    """Parses Python files in a repository into a structured AST RepoIndex."""

    SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".venv", "venv", "build", "dist"}

    def __init__(self, root_dir: Path | str) -> None:
        self.root_dir = Path(root_dir)

    def _iter_python_files(self) -> list[Path]:
        if not self.root_dir.exists():
            raise FileNotFoundError(f"Repository root not found: {self.root_dir}")
        files: list[Path] = []
        for path in sorted(self.root_dir.rglob("*.py")):
            if any(part in self.SKIP_DIRS for part in path.parts):
                continue
            files.append(path)
        return files

    def analyze_file(self, file_path: Path) -> ModuleInfo | None:
        """Parse a single Python file into ModuleInfo, returning None on SyntaxError."""
        source = file_path.read_text(encoding="utf-8", errors="replace")
        try:
            tree = ast.parse(source, filename=str(file_path))
        except SyntaxError:
            return None

        rel = file_path.relative_to(self.root_dir)
        classes: list[ClassInfo] = []
        functions: list[FunctionInfo] = []

        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                functions.append(_extract_function(node))
            elif isinstance(node, ast.ClassDef):
                methods: list[FunctionInfo] = []
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        methods.append(_extract_function(item, prefix=node.name))
                classes.append(
                    ClassInfo(
                        name=node.name,
                        lineno=node.lineno,
                        end_lineno=node.end_lineno or node.lineno,
                        bases=[_unparse_node(b) for b in node.bases],
                        decorators=[_unparse_node(d) for d in node.decorator_list],
                        docstring=ast.get_docstring(node),
                        methods=methods,
                    )
                )

        return ModuleInfo(
            module_name=_path_to_module_name(rel),
            rel_path=rel.as_posix(),
            docstring=ast.get_docstring(tree),
            imports=_extract_imports(tree),
            classes=classes,
            functions=functions,
        )

    def analyze(self) -> RepoIndex:
        """Build a RepoIndex for all parseable Python files under root_dir."""
        modules: list[ModuleInfo] = []
        for py_file in self._iter_python_files():
            info = self.analyze_file(py_file)
            if info is not None:
                modules.append(info)
        return RepoIndex(root_dir=str(self.root_dir.resolve()), modules=modules)
