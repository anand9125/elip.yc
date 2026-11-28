"""Modules talk to each other only through their services (P2-S8, A.3).

A module may not import another module's ``models`` (its tables) or its
``store``. ``app/models.py`` imports every model for Alembic and is the one
exception. Reads of another module's data go through that module's
``service.py`` (or, for ``app.core``, ``app.core.users``; for ``app.llm``, the
names exported from ``app.llm``).
"""

from __future__ import annotations

import ast
from pathlib import Path

import app

APP = Path(app.__file__).parent
MODULES = {p.name for p in APP.iterdir() if p.is_dir() and (p / "__init__.py").exists()}
TABLE_MODULES = {"models", "auth_models", "audit_models", "store"}
ALLOWED_FILES = {APP / "models.py"}


def _imports(tree: ast.AST) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            out.append((node.lineno, node.module))
            out += [(node.lineno, f"{node.module}.{a.name}") for a in node.names]
        elif isinstance(node, ast.Import):
            out += [(node.lineno, a.name) for a in node.names]
    return out


def violations(root: Path = APP) -> list[str]:
    found = []
    for path in sorted(root.rglob("*.py")):
        if path in ALLOWED_FILES:
            continue
        own = path.relative_to(root).parts[0]
        for lineno, name in _imports(ast.parse(path.read_text())):
            parts = name.split(".")
            if len(parts) < 3 or parts[0] != "app" or parts[1] not in MODULES:
                continue
            if parts[1] != own and parts[-1] in TABLE_MODULES:
                found.append(f"{path.relative_to(root)}:{lineno} imports {name}")
    return found


def test_no_module_imports_another_modules_models() -> None:
    assert violations() == []


def test_the_check_catches_a_cross_module_models_import(tmp_path: Path) -> None:
    (tmp_path / "delivery").mkdir()
    (tmp_path / "delivery" / "bad.py").write_text(
        "from app.people.models import Resume\nfrom app.matching import store\n"
        "from app.delivery.models import Digest\n"
    )
    found = violations(tmp_path)
    assert len(found) == 2, found
    assert "app.people.models" in found[0] and "app.matching.store" in found[1]
