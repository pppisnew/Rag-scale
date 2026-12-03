"""AST fitness gates: dependency direction, env isolation, and function length <= 60."""

import ast
import sys
from pathlib import Path

LAYER_ORDER = {
    "errors": 0,
    "config": 1,
    "clients": 2,
    "corpus": 3,
    "index": 4,
    "retrieve": 5,
    "eval": 6,
    "report": 7,
    "services": 8,
    "adapters": 9,
}

MAX_FUNC_LINES = 60


def _layer_of(rel_path: Path) -> str | None:
    parts = rel_path.parts
    if parts[0] == "adapters":
        return "adapters"
    if parts[0] == "rb" and len(parts) >= 2:
        stem = parts[1].removesuffix(".py")
        if stem in LAYER_ORDER:
            return stem
    return None


def _imported_layer(module_name: str) -> str | None:
    parts = module_name.split(".")
    if parts[0] == "adapters":
        return "adapters"
    if parts[0] == "rb" and len(parts) >= 2 and parts[1] in LAYER_ORDER:
        return parts[1]
    return None


def _check_imports(tree: ast.AST, rel_path: Path, src_layer: str | None) -> list[str]:
    errors: list[str] = []
    if src_layer is None:
        return errors
    src_rank = LAYER_ORDER[src_layer]
    for node in ast.walk(tree):
        modules: list[str] = []
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules = [node.module]
        for mod in modules:
            target = _imported_layer(mod)
            if target is not None and LAYER_ORDER[target] > src_rank:
                errors.append(
                    f"{rel_path}:{node.lineno}: forbidden upward import '{mod}' "
                    f"({src_layer} -> {target})"
                )
    return errors


def _check_env_access(tree: ast.AST, rel_path: Path) -> list[str]:
    if rel_path.as_posix() == "rb/config.py":
        return []
    errors: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id == "os" and node.attr in {"environ", "getenv"}:
                errors.append(
                    f"{rel_path}:{node.lineno}: env access forbidden outside rb/config.py"
                )
    return errors


def _check_func_lengths(tree: ast.AST, rel_path: Path) -> list[str]:
    errors: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.end_lineno:
            length = node.end_lineno - node.lineno + 1
            if length > MAX_FUNC_LINES:
                errors.append(
                    f"{rel_path}:{node.lineno}: function '{node.name}' has {length} lines "
                    f"(max {MAX_FUNC_LINES})"
                )
    return errors


def check_repo(root: Path) -> list[str]:
    """Run all AST architecture checks across rb/ and adapters/."""
    violations: list[str] = []
    for pkg in ("rb", "adapters"):
        pkg_dir = root / pkg
        if not pkg_dir.exists():
            continue
        for py_file in sorted(pkg_dir.rglob("*.py")):
            rel = py_file.relative_to(root)
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(rel))
            violations.extend(_check_imports(tree, rel, _layer_of(rel)))
            violations.extend(_check_env_access(tree, rel))
            violations.extend(_check_func_lengths(tree, rel))
    return violations


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    violations = check_repo(root)
    if violations:
        for item in violations:
            sys.stderr.write(f"[ARCH_ERROR] {item}\n")
        return 1
    sys.stdout.write(
        "[ARCH_OK] All dependency, env isolation, and function length checks passed.\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
