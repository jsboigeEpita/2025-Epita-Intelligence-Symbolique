"""AST census of ``IdentifiedFallacy(...)`` constructions and their confidence.

#3767 — the one-shot taxonomy-name fallback wrote ``confidence=0.35``, a
constant of ours. #3029 had removed the other fills and left that site out of
its census. This is the census, re-runnable, counted at the AST and not with a
grep: a grep cannot tell a measured value from an invented one, nor a keyword
from a positional argument, nor follow an import alias.

Every construction of the model under ``argumentation_analysis/`` is listed
with the class of its confidence argument:

- ``literal``     a constant written at the call, or a name the same file
                  binds to a constant (module or class level);
- ``unmeasured``  the constant ``None`` (or an empty string): absence, written;
- ``expression``  computed at the call (``fallacy_measured_fields(x)[0]``,
                  ``.get("confidence")``...);
- ``unresolved``  a name bound to something else, a positional ``*args``, or a
  ``**kwargs`` expansion;
- ``absent``      no confidence argument: the model's default (``None``).

``literal`` is the class to read one by one: each is either a measurement
carried under a constant name or an invented number. ``unresolved`` is read
the same way, by hand: the census does not follow the binding.

What the census does not see, by construction: a confidence written on a dict
that never passes through the model, an attribute assigned after construction
(``fallacy.confidence = 0.5``), and a constant bound in another module.

Usage, from the checkout root::

    python scripts/diagnostics/census_fallacy_confidence.py            # table
    python scripts/diagnostics/census_fallacy_confidence.py --by-kind   # counts
    python scripts/diagnostics/census_fallacy_confidence.py --self-check

Exit codes: 0 census taken, 2 the census saw no construction at all (a broken
walk reads exactly like a clean tree), 1 self-check failed.
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path
from typing import Dict, List, Tuple

MODEL = "IdentifiedFallacy"
MODEL_FILE = Path("argumentation_analysis/plugins/identification_models.py")
ROOT = Path("argumentation_analysis")
KINDS = ("literal", "unmeasured", "expression", "unresolved", "absent")

Row = Tuple[str, int, str, str]


def _literal(node: ast.AST) -> Tuple[bool, object]:
    """``(True, value)`` for a constant node, a signed number included."""
    if isinstance(node, ast.Constant):
        return True, node.value
    if (
        isinstance(node, ast.UnaryOp)
        and isinstance(node.op, (ast.USub, ast.UAdd))
        and isinstance(node.operand, ast.Constant)
        and isinstance(node.operand.value, (int, float))
        and not isinstance(node.operand.value, bool)
    ):
        value = node.operand.value
        return True, (-value if isinstance(node.op, ast.USub) else value)
    return False, None


def _constant_bindings(tree: ast.AST) -> Dict[str, object]:
    """Simple names that a module-level or class-level statement of this file
    binds to a literal (``DEFAULT = 0.7``)."""
    bindings: Dict[str, object] = {}
    scopes: List[ast.AST] = [tree] + [
        node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)
    ]
    for scope in scopes:
        for stmt in getattr(scope, "body", []):
            if isinstance(stmt, ast.Assign):
                targets = [t for t in stmt.targets if isinstance(t, ast.Name)]
            elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                targets = [stmt.target]
            else:
                continue
            if stmt.value is None:
                continue
            is_literal, value = _literal(stmt.value)
            if is_literal:
                for target in targets:
                    bindings.setdefault(target.id, value)
    return bindings


def _model_names(tree: ast.AST) -> set:
    """The local names that denote the model in this file."""
    names = {MODEL}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == MODEL:
                    names.add(alias.asname or alias.name)
    return names


def _is_construction(node: ast.AST, names: set) -> bool:
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    if isinstance(func, ast.Name):
        return func.id in names
    return isinstance(func, ast.Attribute) and func.attr == MODEL


def _describe(
    node: ast.AST, bindings: Dict[str, object], prefix: str
) -> Tuple[str, str]:
    """``(kind, detail)`` of one confidence argument."""
    is_literal, value = _literal(node)
    if is_literal:
        kind = "unmeasured" if value is None or value == "" else "literal"
        return kind, f"{prefix}{value!r}"
    if isinstance(node, ast.Name) and node.id in bindings:
        return "literal", f"{prefix}{node.id} = {bindings[node.id]!r}"
    if (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id in ("self", "cls")
        and node.attr in bindings
    ):
        bound = bindings[node.attr]
        return "literal", f"{prefix}{node.value.id}.{node.attr} = {bound!r}"
    detail = f"{prefix}{ast.unparse(node)}"
    if isinstance(node, (ast.Name, ast.Attribute)):
        return "unresolved", detail
    return "expression", detail


def _classify(
    node: ast.Call, bindings: Dict[str, object], confidence_index: int
) -> Tuple[str, str]:
    """``(kind, detail)`` of the confidence argument of one construction."""
    positional = node.args[: confidence_index + 1]
    if any(isinstance(arg, ast.Starred) for arg in positional):
        return "unresolved", "*args before the confidence position"
    if len(positional) > confidence_index:
        return _describe(positional[confidence_index], bindings, "positional ")
    has_expansion = False
    for keyword in node.keywords:
        if keyword.arg == "confidence":
            return _describe(keyword.value, bindings, "")
        if keyword.arg is None:
            has_expansion = True
    if has_expansion:
        return "unresolved", "**kwargs expansion"
    return "absent", "default (None)"


def _parse(path: Path) -> ast.AST:
    return ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))


def _confidence_index(model_tree: ast.AST) -> int:
    """The position of ``confidence`` in the model's declared fields."""
    for node in ast.walk(model_tree):
        if isinstance(node, ast.ClassDef) and node.name == MODEL:
            fields = [
                stmt.target.id
                for stmt in node.body
                if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)
            ]
            return fields.index("confidence")
    raise ValueError(f"{MODEL} not declared in {MODEL_FILE}")


def _rows(tree: ast.AST, path: Path, confidence_index: int) -> List[Row]:
    names = _model_names(tree)
    bindings = _constant_bindings(tree)
    rows: List[Row] = []
    for node in ast.walk(tree):
        if _is_construction(node, names):
            kind, detail = _classify(node, bindings, confidence_index)
            rows.append((path.as_posix(), node.lineno, kind, detail))
    return rows


def _self_check(confidence_index: int) -> int:
    """One snippet per class, two details, a negative control, and the model's
    own field order. ``detail`` is a text the row must carry."""
    fields = "fallacy_type='t', taxonomy_pk='p', explanation='e'"
    cases = [
        ("literal", f"IdentifiedFallacy({fields}, confidence=0.35)", "literal", "0.35"),
        (
            "named constant",
            f"D = 0.7\nIdentifiedFallacy({fields}, confidence=D)",
            "literal",
            "D = 0.7",
        ),
        (
            "positional",
            "IdentifiedFallacy('t', 'p', '', 'e', None, 0.5)",
            "literal",
            "positional 0.5",
        ),
        (
            "import alias",
            f"from x import IdentifiedFallacy as F\nF({fields}, confidence=0.9)",
            "literal",
            "0.9",
        ),
        (
            "written absence",
            f"IdentifiedFallacy({fields}, confidence=None)",
            "unmeasured",
            "",
        ),
        (
            "expression",
            f"IdentifiedFallacy({fields}, confidence=f(x)[0])",
            "expression",
            "",
        ),
        ("expansion", f"IdentifiedFallacy({fields}, **rest)", "unresolved", ""),
        ("absent", f"IdentifiedFallacy({fields})", "absent", ""),
        ("negative control", f"Other({fields}, confidence=0.5)", "", ""),
    ]
    failures = 0
    for label, source, want, detail in cases:
        rows = _rows(ast.parse(source), Path("<snippet>"), confidence_index)
        if len(rows) != (0 if want == "" else 1) or any(
            kind != want or detail not in text for _, _, kind, text in rows
        ):
            failures += 1
            print(
                f"SELF-CHECK FAILED: {label!r} gave {rows}, expected {want!r} {detail!r}"
            )
    if confidence_index != 5:
        failures += 1
        print(f"SELF-CHECK FAILED: confidence is field {confidence_index}, expected 5")
    print(
        f"self-check: {len(cases)} snippets + the model's field order, "
        f"{failures} failure(s)"
    )
    return 1 if failures else 0


def _main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--root", default=str(ROOT), type=Path)
    parser.add_argument("--by-kind", action="store_true", help="counts only")
    parser.add_argument("--self-check", action="store_true", help="controls, no census")
    args = parser.parse_args(argv)

    confidence_index = _confidence_index(_parse(MODEL_FILE))
    if args.self_check:
        return _self_check(confidence_index)

    paths = sorted(args.root.rglob("*.py"))
    rows: List[Row] = []
    errors = 0
    for path in paths:
        try:
            tree = _parse(path)
        except (SyntaxError, UnicodeError, ValueError) as error:
            errors += 1
            print(f"PARSE ERROR {path}: {error}", file=sys.stderr)
            continue
        rows.extend(_rows(tree, path, confidence_index))

    by_kind: Dict[str, int] = {}
    for _, _, kind, _ in rows:
        by_kind[kind] = by_kind.get(kind, 0) + 1
    print(
        f"files parsed: {len(paths)} | parse errors: {errors} | "
        f"{MODEL} constructions: {len(rows)}"
    )
    for kind in KINDS:
        print(f"  {kind:<12} {by_kind.get(kind, 0)}")
    if not rows:
        print("The census saw no construction: the walk is broken, not the tree clean.")
        return 2
    if not args.by_kind:
        for path, line, kind, detail in sorted(rows):
            print(f"  {kind:<12} {path}:{line}  confidence: {detail}")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
