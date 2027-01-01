import ast
from pathlib import Path

DOMAIN_ROOTS = [
    Path("src/faceless_pipeline/channels/domain"),
    Path("src/faceless_pipeline/planning/domain"),
    Path("src/faceless_pipeline/research/domain"),
    Path("src/faceless_pipeline/scripting/domain"),
    Path("src/faceless_pipeline/assets/domain"),
    Path("src/faceless_pipeline/production/domain"),
    Path("src/faceless_pipeline/publishing/domain"),
    Path("src/faceless_pipeline/analytics/domain"),
    Path("src/faceless_pipeline/quality/domain"),
    Path("src/faceless_pipeline/evaluation/domain"),
    Path("src/faceless_pipeline/improvement/domain"),
    Path("src/faceless_pipeline/shared_kernel"),
]

FORBIDDEN_PREFIXES = (
    "faceless_pipeline.infrastructure",
    "httpx",
    "yaml",
)


def test_domain_layer_does_not_import_infrastructure(repo_root):
    for root in DOMAIN_ROOTS:
        for path in (repo_root / root).rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                names: list[str] = []
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module]
                for name in names:
                    assert not name.startswith(FORBIDDEN_PREFIXES), f"{path} imports {name}"
