"""Core mite must not depend on plugins: plugins register with core through
entry points, so third parties can add their own without changing core."""

import ast
from pathlib import Path

import mite

CORE = Path(mite.__file__).parent


def _plugin_imports(path):
    """Imports of plugin packages (mite_*) anywhere in a module, including
    inside functions, where they'd only fail when called."""
    for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names = [node.module]
        else:
            continue
        for name in names:
            if name.split(".")[0].startswith("mite_"):
                yield f"{path.relative_to(CORE.parent)}:{node.lineno} imports {name}"


def test_core_mite_imports_no_plugin():
    found = [hit for path in sorted(CORE.rglob("*.py")) for hit in _plugin_imports(path)]
    assert not found, "\n".join(found)
