#!/usr/bin/env python3
"""Static contract linter verifying RPC method names and Studio UI enum literals.

Zero third-party dependencies (stdlib only). Checks:
1. Every literal RPC method invoked from `desktop/src/` (excluding `__tests__`)
   or `backend/app/cli/main.py` is registered in `backend/app/cli/server_daemon.py`.
2. `WizardParadigm` literals in `backend/app/ingestion/ai_architect.py` match the
   System Wizard `<select>` options in `RulesetAndCompendiumStudio.tsx`.
3. `CommandScope` literals in `backend/app/mud_parser/custom_commands.py` match the
   Custom Command scope `<select>` options in `RulesetAndCompendiumStudio.tsx`.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SERVER_DAEMON = REPO_ROOT / "backend" / "app" / "cli" / "server_daemon.py"
CLI_MAIN = REPO_ROOT / "backend" / "app" / "cli" / "main.py"
AI_ARCHITECT = REPO_ROOT / "backend" / "app" / "ingestion" / "ai_architect.py"
CUSTOM_COMMANDS = REPO_ROOT / "backend" / "app" / "mud_parser" / "custom_commands.py"
DESKTOP_SRC = REPO_ROOT / "desktop" / "src"
STUDIO_TSX = DESKTOP_SRC / "features" / "studios" / "RulesetAndCompendiumStudio.tsx"

RPC_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
TS_RPC_CALL_RE = re.compile(
    r"""\b(?:client\.rpc|callRpc|session\.callRpc|onLibraryRpc)(?:<[^>()]*>)?\(\s*["']([a-z][a-z0-9_]*\.[a-z][a-z0-9_]*)["']""",
    re.MULTILINE,
)
PY_RPC_CALL_RE = re.compile(
    r"""\b(?:rpc\.call|_rpc_call)\(\s*["']([a-z][a-z0-9_]*\.[a-z][a-z0-9_]*)["']""",
    re.MULTILINE,
)


def _extract_server_rpc_methods(path: Path) -> set[str]:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    methods: set[str] = set()

    def _collect_set_strings(node: ast.AST) -> None:
        if isinstance(node, (ast.Set, ast.List, ast.Tuple)):
            for elt in node.elts:
                if (
                    isinstance(elt, ast.Constant)
                    and isinstance(elt.value, str)
                    and RPC_NAME_RE.match(elt.value)
                ):
                    methods.add(elt.value)

    named_sets: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and (
            len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, (ast.Set, ast.List, ast.Tuple))
        ):
            vals = {
                elt.value
                for elt in node.value.elts
                if isinstance(elt, ast.Constant)
                and isinstance(elt.value, str)
                and RPC_NAME_RE.match(elt.value)
            }
            if vals:
                named_sets[node.targets[0].id] = vals

        if (
            isinstance(node, ast.Compare)
            and isinstance(node.left, ast.Name)
            and node.left.id in {"method", "rpc_method"}
        ):
            for op, comp in zip(node.ops, node.comparators, strict=False):
                if isinstance(op, ast.Eq) and isinstance(comp, ast.Constant):
                    if isinstance(comp.value, str) and RPC_NAME_RE.match(comp.value):
                        methods.add(comp.value)
                elif isinstance(op, ast.In):
                    if isinstance(comp, (ast.Set, ast.List, ast.Tuple)):
                        _collect_set_strings(comp)
                    elif isinstance(comp, ast.Name) and comp.id in named_sets:
                        methods.update(named_sets[comp.id])

        # Also support dict dispatch tables keyed by RPC name if present
        if isinstance(node, ast.Dict):
            for key in node.keys:
                if (
                    isinstance(key, ast.Constant)
                    and isinstance(key.value, str)
                    and RPC_NAME_RE.match(key.value)
                    and key.value.split(".")[0]
                    in {
                        "campaign",
                        "session",
                        "timeline",
                        "usage",
                        "system",
                        "package",
                        "seat",
                        "ruleset",
                        "mud",
                        "lobby",
                        "admin",
                        "vtt",
                        "sheet",
                        "handout",
                        "director",
                        "studio",
                        "safety",
                        "module",
                    }
                ):
                    methods.add(key.value)

    return methods


def _extract_literal_union(path: Path, alias_name: str) -> set[str]:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    for node in tree.body:
        if isinstance(node, ast.Assign) and (
            len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == alias_name
            and isinstance(node.value, ast.Subscript)
            and isinstance(node.value.slice, ast.Tuple)
        ):
            return {
                elt.value
                for elt in node.value.slice.elts
                if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
            }
    raise RuntimeError(f"Could not find Literal alias '{alias_name}' in {path}")


def _extract_select_options(tsx_source: str, id_var: str) -> list[str]:
    pattern = re.compile(
        rf"<select[^>]*id=\{{{re.escape(id_var)}\}}[^>]*>(.*?)</select>",
        re.DOTALL,
    )
    match = pattern.search(tsx_source)
    if not match:
        raise RuntimeError(f"Could not find <select id={{{id_var}}}> in {STUDIO_TSX}")
    return re.findall(r'<option\s+value="([^"]+)"', match.group(1))


def main() -> int:
    errors: list[str] = []
    server_methods = _extract_server_rpc_methods(SERVER_DAEMON)
    checked_calls = 0

    for ts_file in sorted(DESKTOP_SRC.rglob("*")):
        if not ts_file.is_file() or ts_file.suffix not in {".ts", ".tsx"}:
            continue
        if "__tests__" in ts_file.parts:
            continue
        text = ts_file.read_text(encoding="utf-8")
        for m in TS_RPC_CALL_RE.finditer(text):
            method = m.group(1)
            checked_calls += 1
            if method not in server_methods:
                line_no = text.count("\n", 0, m.start()) + 1
                rel = ts_file.relative_to(REPO_ROOT)
                errors.append(f"{rel}:{line_no}: unknown RPC method '{method}'")

    cli_text = CLI_MAIN.read_text(encoding="utf-8")
    for m in PY_RPC_CALL_RE.finditer(cli_text):
        method = m.group(1)
        checked_calls += 1
        if method not in server_methods:
            line_no = cli_text.count("\n", 0, m.start()) + 1
            rel = CLI_MAIN.relative_to(REPO_ROOT)
            errors.append(f"{rel}:{line_no}: unknown RPC method '{method}'")

    studio_text = STUDIO_TSX.read_text(encoding="utf-8")

    expected_paradigms = _extract_literal_union(AI_ARCHITECT, "WizardParadigm")
    actual_paradigms = set(_extract_select_options(studio_text, "wizParadigmId"))
    if actual_paradigms != expected_paradigms:
        errors.append(
            f"WizardParadigm mismatch in {STUDIO_TSX.relative_to(REPO_ROOT)}: "
            f"missing={sorted(expected_paradigms - actual_paradigms)} "
            f"extra={sorted(actual_paradigms - expected_paradigms)}"
        )

    expected_scopes = _extract_literal_union(CUSTOM_COMMANDS, "CommandScope")
    actual_scopes = set(_extract_select_options(studio_text, "cmdScopeId"))
    if actual_scopes != expected_scopes:
        errors.append(
            f"CommandScope mismatch in {STUDIO_TSX.relative_to(REPO_ROOT)}: "
            f"missing={sorted(expected_scopes - actual_scopes)} "
            f"extra={sorted(actual_scopes - expected_scopes)}"
        )

    if errors:
        print("RPC & Studio UI contract check FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print(
        f"RPC & Studio UI contracts OK "
        f"({len(server_methods)} server methods, {checked_calls} client/CLI calls, "
        f"{len(expected_paradigms)} WizardParadigm, {len(expected_scopes)} CommandScope values)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
