"""Feature checklist coverage (DEC-061): deterministic, no LLM call.

The Manager lists the requirement's user-visible features, each with the snake_case name of the
function or method meant to implement it. This module checks the generated code with the AST:
a feature counts as implemented only if a function, method or class with that name exists AND
has a real body (not just pass / ... / a docstring / raise NotImplementedError). A name alone
never counts, so the check rewards implemented behaviour, not matching words.
"""

import ast
import os
from typing import Dict, Iterable, List


def _camel(code_name: str) -> str:
    return "".join(part.capitalize() for part in code_name.split("_") if part)


def _is_trivial_stmt(stmt: ast.stmt) -> bool:
    if isinstance(stmt, ast.Pass):
        return True
    if isinstance(stmt, ast.Expr) and isinstance(getattr(stmt, "value", None), ast.Constant):
        return True  # docstring or bare ...
    if isinstance(stmt, ast.Raise):
        exc = stmt.exc
        target = exc.func if isinstance(exc, ast.Call) else exc
        return isinstance(target, ast.Name) and target.id == "NotImplementedError"
    return False


def _has_real_body(node: ast.AST) -> bool:
    if isinstance(node, ast.ClassDef):
        return any(
            isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and _has_real_body(n) for n in node.body
        )
    body = getattr(node, "body", [])
    return any(not _is_trivial_stmt(s) for s in body)


def defined_names(py_files: Dict[str, str]) -> Dict[str, bool]:
    """Every function, method and class name in the code -> whether one definition has a real body."""
    found: Dict[str, bool] = {}
    for fname, code in py_files.items():
        if os.path.basename(fname).startswith("test_"):
            continue  # a feature implemented only inside a test file does not count
        try:
            tree = ast.parse(code)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                key = node.name.lower()
                found[key] = found.get(key, False) or _has_real_body(node)
    return found


def read_py_files(workspace_path: str) -> Dict[str, str]:
    files: Dict[str, str] = {}
    for root, _, names in os.walk(workspace_path):
        if any(x in root for x in (".git", "__pycache__", ".mas_snapshots")):
            continue
        for n in names:
            if n.endswith(".py"):
                p = os.path.join(root, n)
                try:
                    with open(p, "r", encoding="utf-8") as fh:
                        files[os.path.relpath(p, workspace_path).replace("\\", "/")] = fh.read()
                except OSError:
                    pass
    return files


def check_features(features: Iterable[dict], py_files: Dict[str, str]) -> dict:
    """Returns {"total", "implemented", "missing": [feature dicts], "coverage", "findings": [str]}."""
    feats = [f for f in (features or []) if isinstance(f, dict) and f.get("code_name")]
    names = defined_names(py_files)
    missing, stubs = [], []
    for f in feats:
        code = str(f["code_name"]).lower()
        hit = [k for k in (code, _camel(code).lower()) if k in names]
        if not hit:
            missing.append(f)
        elif not any(names[k] for k in hit):
            stubs.append(f)
    not_done = missing + stubs
    findings = [
        f"Feature not implemented: '{f['name']}' (no function, method or class named `{f['code_name']}`)."
        for f in missing
    ] + [
        f"Feature is only a stub: '{f['name']}' (`{f['code_name']}` has no working body)."
        for f in stubs
    ]
    total = len(feats)
    return {
        "total": total,
        "implemented": total - len(not_done),
        "missing": not_done,
        "coverage": (total - len(not_done)) / total if total else 1.0,
        "findings": findings,
    }


def check_workspace(features: Iterable[dict], workspace_path: str) -> dict:
    return check_features(features, read_py_files(workspace_path))


def features_prompt(features: Iterable[dict]) -> str:
    """Developer prompt section listing the checklist (empty when there is none)."""
    feats = [f for f in (features or []) if isinstance(f, dict) and f.get("code_name")]
    if not feats:
        return ""
    lines = "\n".join(f"- {f['name']}: implement as `{f['code_name']}`" for f in feats)
    return (
        "Feature Checklist (every feature must work; implement each in a function or method with the given name, "
        "outside test files; it is checked automatically):\n" + lines + "\n"
    )
