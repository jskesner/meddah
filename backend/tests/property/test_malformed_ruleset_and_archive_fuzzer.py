"""Hypothesis fuzzers for malformed RulesetSchema payloads and hostile .rpgrules archives."""

from __future__ import annotations

import contextlib
import io
import json
import zipfile
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from app.ingestion.balance_simulator import lint_ruleset_schema
from app.ingestion.deterministic_ingestor import (
    DocumentParseError,
    IngestionValidationError,
    safe_extract_ruleset_archive,
)
from app.ruleset_vm import RulesetSchema
from app.storage import import_ruleset_package

pytestmark = pytest.mark.zero_ai

_JSON_SCALARS = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(min_value=-10_000, max_value=10_000),
    st.floats(allow_nan=False, allow_infinity=False),
    st.text(max_size=64),
)
_FUZZ_VALUES = st.recursive(
    _JSON_SCALARS,
    lambda children: st.one_of(
        st.lists(children, max_size=4),
        st.dictionaries(st.text(min_size=1, max_size=16), children, max_size=4),
    ),
    max_leaves=12,
)
_BAD_AST = st.sampled_from(
    [
        "__import__('os').system('id')",
        "eval('1+1')",
        "1 + * 2",
        "(" * 20 + "1",
        "prop_a + missing_b",
        "a / 0",
        "",
    ]
)


@settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(payload=st.dictionaries(st.text(min_size=1, max_size=20), _FUZZ_VALUES, max_size=6))
def test_fuzz_malformed_ruleset_schema_rejects_safely(payload: dict[str, object]) -> None:
    """Arbitrary malformed dicts must fail cleanly via ValidationError/ValueError, never crash."""
    try:
        rs = RulesetSchema.model_validate(payload)
    except (ValidationError, ValueError, TypeError):
        return
    # If randomly valid, graph validation & static linting must stay crash-free.
    _ = rs.validate_graph()
    _ = lint_ruleset_schema(rs)


@settings(max_examples=15, deadline=None)
@given(formula=_BAD_AST)
def test_fuzz_malformed_and_cyclic_ast_formulas_reject_safely(formula: str) -> None:
    """Hostile, cyclic, or syntactically invalid AST formulas must fail cleanly."""
    payload: dict[str, object] = {
        "manifest": {
            "package_id": "fuzz_ast",
            "package_type": "ruleset",
            "name": "Fuzz AST",
            "version": "0.1.0",
        },
        "properties": {
            "alpha": {
                "prop_id": "alpha",
                "label": "Alpha",
                "value_kind": "int",
                "default_value": 1,
                "formula": formula,
            },
            "beta": {
                "prop_id": "beta",
                "label": "Beta",
                "value_kind": "int",
                "default_value": 1,
                "formula": "alpha + 1",
            },
        },
    }
    try:
        rs = RulesetSchema.model_validate(payload)
    except (ValidationError, ValueError):
        return
    _ = rs.validate_graph()
    _ = lint_ruleset_schema(rs)


@settings(
    max_examples=25,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(raw_bytes=st.binary(max_size=512))
def test_fuzz_random_bytes_archive_rejected_safely(tmp_path: Path, raw_bytes: bytes) -> None:
    """Random binary garbage passed as .rpgrules must raise controlled errors only."""
    arc = tmp_path / "fuzz_random.rpgrules"
    arc.write_bytes(raw_bytes)
    for fn in (safe_extract_ruleset_archive, import_ruleset_package):
        with contextlib.suppress(
            DocumentParseError, ValidationError, ValueError, zipfile.BadZipFile, KeyError
        ):
            fn(arc)


@settings(
    max_examples=15,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    bad_member=st.sampled_from(
        [
            "../../evil.txt",
            "/etc/passwd",
            "subdir/../../../escape.json",
            "ruleset.json",
        ]
    ),
    body=st.binary(max_size=128),
)
def test_fuzz_zip_slip_and_bad_utf8_archives_never_escape(
    tmp_path: Path,
    bad_member: str,
    body: bytes,
) -> None:
    """Zip-Slip entries and malformed UTF-8 JSON inside .rpgrules never escape extraction dir."""
    extract_root = tmp_path / "extract"
    extract_root.mkdir(exist_ok=True)
    escape_sentinel = tmp_path / "evil.txt"
    if escape_sentinel.exists():
        escape_sentinel.unlink()

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(bad_member, body)
        if bad_member != "ruleset.json":
            zf.writestr("ruleset.json", json.dumps({"invalid": True}))
    arc = tmp_path / "hostile.rpgrules"
    arc.write_bytes(buf.getvalue())

    for fn in (safe_extract_ruleset_archive, import_ruleset_package):
        with contextlib.suppress(
            DocumentParseError,
            IngestionValidationError,
            ValidationError,
            ValueError,
            zipfile.BadZipFile,
            KeyError,
            UnicodeDecodeError,
        ):
            fn(arc)
    assert not escape_sentinel.exists()
