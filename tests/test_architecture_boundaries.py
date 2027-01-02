"""Static dependency rules for the modular monolith (C2.1).

Inspect imports in every scope, including TYPE_CHECKING and relative imports.
Exceptions are exact edges, not context-wide permissions. Remove an exception
and its ledger entry when its dependency is retired.
"""

import ast
import importlib.util
import sys
from pathlib import Path

PACKAGE = "faceless_pipeline"

# Existing edges only; see docs/architecture.md, Architecture enforcement.
DOMAIN_EXCEPTIONS = {
    (
        "faceless_pipeline.research.domain.model",
        "faceless_pipeline.quality.domain.model",
        "SourceCitation",
    ),
    (
        "faceless_pipeline.evaluation.domain.services",
        "faceless_pipeline.quality.domain.reference_fidelity",
        "ReferenceFidelityPolicy",
    ),
}
APPLICATION_EXCEPTIONS = {
    (
        "faceless_pipeline.analytics.application.record_run",
        "faceless_pipeline.orchestration.handoff",
        "HandoffDocument",
    ),
}


def module_name(path: Path, source: Path) -> str:
    parts = list(path.relative_to(source).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def import_refs(text: str, module: str, is_package: bool, modules: set[str]):
    """Resolve import statements to (module, symbol), without importing code."""
    package = module if is_package else module.rpartition(".")[0]
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, ""
        elif isinstance(node, ast.ImportFrom):
            base = (
                importlib.util.resolve_name("." * node.level + (node.module or ""), package)
                if node.level
                else node.module or ""
            )
            for alias in node.names:
                candidate = f"{base}.{alias.name}"
                if candidate in modules:
                    yield candidate, ""
                else:
                    yield base, alias.name


def source_modules(source: Path) -> dict[str, Path]:
    return {module_name(path, source): path for path in (source / PACKAGE).rglob("*.py")}


def dependencies(source: Path):
    paths = source_modules(source)
    for module, path in sorted(paths.items()):
        refs = import_refs(path.read_text(encoding="utf-8"), module, path.name == "__init__.py", set(paths))
        for target, symbol in refs:
            yield module, target, symbol


def test_import_resolution_covers_absolute_relative_and_package_imports():
    modules = {
        "faceless_pipeline.quality.domain.model",
        "faceless_pipeline.research.domain.model",
        "faceless_pipeline.shared_kernel",
    }
    text = (
        "from ...quality.domain.model import SourceCitation as Citation\n"
        "from . import model\n"
        "from faceless_pipeline import shared_kernel\n"
        "import faceless_pipeline.quality.domain.model as m\n"
        "from .model import TopicCandidate\n"
    )
    assert set(import_refs(text, "faceless_pipeline.research.domain.services", False, modules)) == {
        ("faceless_pipeline.quality.domain.model", "SourceCitation"),
        ("faceless_pipeline.research.domain.model", ""),
        ("faceless_pipeline.shared_kernel", ""),
        ("faceless_pipeline.quality.domain.model", ""),
        ("faceless_pipeline.research.domain.model", "TopicCandidate"),
    }
    assert set(import_refs("from . import model", "faceless_pipeline.research.domain", True, modules)) == {
        ("faceless_pipeline.research.domain.model", "")
    }


def test_domain_and_shared_kernel_dependencies(repo_root):
    violations = set()
    observed_exceptions = set()
    for module, target, symbol in dependencies(repo_root / "src"):
        parts = module.split(".")
        shared = parts[1] == "shared_kernel"
        domain = len(parts) >= 3 and parts[2] == "domain"
        if not (shared or domain):
            continue
        target_parts = target.split(".")
        edge = (module, target, symbol)
        if target_parts[0] != PACKAGE:
            if target_parts[0] not in sys.stdlib_module_names:
                violations.add(edge)
        elif len(target_parts) < 2:
            violations.add(edge)
        elif shared:
            if target_parts[1] != "shared_kernel":
                violations.add(edge)
        elif target_parts[1] == "shared_kernel":
            continue
        elif target_parts[1] == parts[1] and len(target_parts) >= 3 and target_parts[2] == "domain":
            continue
        elif edge in DOMAIN_EXCEPTIONS:
            observed_exceptions.add(edge)
        else:
            violations.add(edge)
    assert not violations, f"Forbidden domain dependencies: {sorted(violations)}"
    assert observed_exceptions == DOMAIN_EXCEPTIONS, "Remove stale domain exceptions and update the ledger"


def test_application_does_not_depend_on_concrete_outer_layers(repo_root):
    violations = set()
    observed_exceptions = set()
    for module, target, symbol in dependencies(repo_root / "src"):
        parts = module.split(".")
        if len(parts) < 3 or parts[2] != "application":
            continue
        target_parts = target.split(".")
        if target_parts[0] != PACKAGE:
            continue
        if len(target_parts) >= 2 and target_parts[1] in {"infrastructure", "interfaces", "orchestration", "tools"}:
            edge = (module, target, symbol)
            if edge in APPLICATION_EXCEPTIONS:
                observed_exceptions.add(edge)
            else:
                violations.add(edge)
    assert not violations, f"Forbidden application dependencies: {sorted(violations)}"
    assert observed_exceptions == APPLICATION_EXCEPTIONS, "Remove stale application exceptions and update the ledger"
