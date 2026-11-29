"""Guard against runtime imports that are missing from requirements.txt.

The test environment has dev dependencies installed, so a module used at
runtime but listed only in requirements-dev.txt would pass every other test
and then fail inside the container.
"""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IMPORT_TO_PACKAGE = {"fastapi": "fastapi", "sqlalchemy": "sqlalchemy", "jinja2": "jinja2", "httpx": "httpx",
                     "uvicorn": "uvicorn", "psycopg": "psycopg", "multipart": "python-multipart"}


def test_runtime_imports_are_in_requirements():
    required = {line.split(">")[0].split("[")[0].split("=")[0].strip().lower()
                for line in (ROOT / "requirements.txt").read_text().splitlines() if line.strip() and not line.startswith("#")}
    missing = set()
    for pkg in ("app", "spr", "catalogue", "terminology", "events"):
        for path in (ROOT / pkg).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                        [node.module] if isinstance(node, ast.ImportFrom) and node.module and node.level == 0 else []
                for name in names:
                    top = name.split(".")[0]
                    if top in sys.stdlib_module_names or top in ("app", "spr", "catalogue", "terminology", "events"):
                        continue
                    if IMPORT_TO_PACKAGE.get(top, top) not in required:
                        missing.add(f"{top} (imported in {path.relative_to(ROOT)})")
    assert not missing, f"Add to requirements.txt: {sorted(missing)}"
