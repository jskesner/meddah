"""Verify required DoD governance/docs files, portable doc links, and dependency licenses."""

from __future__ import annotations

import importlib.metadata
import re
import sys
from pathlib import Path

REQUIRED_FILES: tuple[str, ...] = (
    "LICENSE",
    "README.md",
    "ROADMAP.md",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "THIRD_PARTY_NOTICES.md",
    "docs/CONTRIBUTING.md",
    "docs/ruleset-authoring.md",
    "docs/quickstart.md",
    "docs/architecture.md",
    "docs/errors.md",
)

FORBIDDEN_LICENSE_RE = re.compile(
    r"\b(proprietary|commercial only|non-commercial|nc-nd|sspl|bsl)\b",
    re.IGNORECASE,
)


def check_required_files(repo_root: Path) -> list[str]:
    """Ensure every required governance and documentation file exists and is non-empty."""
    errors: list[str] = []
    for rel in REQUIRED_FILES:
        target = repo_root / rel
        if not target.is_file():
            errors.append(f"Missing required DoD file: {rel}")
        elif target.stat().st_size == 0:
            errors.append(f"Empty required DoD file: {rel}")
    return errors


def check_no_local_file_uris(repo_root: Path) -> list[str]:
    """Ensure docs contain zero non-portable local file:/// URIs."""
    errors: list[str] = []
    docs_root = repo_root / "docs"
    if not docs_root.is_dir():
        return errors
    for md_path in sorted(docs_root.rglob("*.md")):
        text = md_path.read_text(encoding="utf-8", errors="replace")
        for lineno, line in enumerate(text.splitlines(), start=1):
            if "file:///" in line:
                rel = md_path.relative_to(repo_root)
                errors.append(f"Non-portable file:/// URI in {rel}:{lineno}")
    return errors


def check_python_licenses() -> tuple[int, list[str]]:
    """Inspect installed Python distribution license metadata for incompatible terms."""
    errors: list[str] = []
    checked = 0
    for dist in importlib.metadata.distributions():
        checked += 1
        meta = dist.metadata
        name = meta.get("Name", "<unknown>")
        lic = " ".join(
            [
                meta.get("License-Expression") or "",
                meta.get("License") or "",
                " ".join(c for c in meta.get_all("Classifier", []) if c.startswith("License ::")),
            ]
        )
        if FORBIDDEN_LICENSE_RE.search(lic):
            errors.append(f"Incompatible license term on package '{name}': {lic[:120]}")
    return checked, errors


def main() -> int:
    """Run DoD docs, portable link, and license hygiene checks."""
    repo_root = Path(__file__).resolve().parent.parent
    errors: list[str] = []
    errors.extend(check_required_files(repo_root))
    errors.extend(check_no_local_file_uris(repo_root))
    checked, lic_errors = check_python_licenses()
    errors.extend(lic_errors)

    if errors:
        for err in errors:
            print(f"[hygiene-fail] {err}", file=sys.stderr)
        return 1

    print(
        f"[hygiene-ok] {len(REQUIRED_FILES)} DoD docs present, "
        f"0 file:/// URIs in docs/, {checked} Python packages license-checked."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
