"""Zero-AI unit tests for PR 8C headless secrets.enc vault and CLI aliases."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
from typing import cast

import pytest

from app.cli.main import main
from app.cli.secrets_store import HeadlessSecretsStore

pytestmark = pytest.mark.zero_ai

REPO_ROOT = Path(__file__).resolve().parents[3]
RULES_LIGHT_PATH = (
    REPO_ROOT / "sample_rulesets" / "conformance" / "rules_light_narrative" / "ruleset.json"
)


def test_headless_secrets_store_round_trip_permissions_and_tamper_detection(
    tmp_path: Path,
) -> None:
    """HeadlessSecretsStore encrypts secrets, avoids plaintext leaks, and rejects tampering."""
    cfg_dir = tmp_path / "cfg"
    vault = HeadlessSecretsStore(cfg_dir, passphrase="unit-test-passphrase")

    vault.set_secret("openai_api_key", "sk-secret-value-12345")
    vault.set_secret("anthropic_api_key", "sk-ant-99999")
    assert vault.list_keys() == ["anthropic_api_key", "openai_api_key"]
    assert vault.get_secret("openai_api_key") == "sk-secret-value-12345"
    assert vault.get_secret("missing_key") is None

    raw_disk = vault.secrets_path.read_text(encoding="utf-8")
    assert "sk-secret-value-12345" not in raw_disk
    assert "sk-ant-99999" not in raw_disk
    if os.name == "posix":
        assert (vault.secrets_path.stat().st_mode & 0o777) == 0o600

    # Reload from disk with same passphrase
    vault2 = HeadlessSecretsStore(cfg_dir, passphrase="unit-test-passphrase")
    assert vault2.get_secret("anthropic_api_key") == "sk-ant-99999"
    assert vault2.delete_secret("anthropic_api_key") is True
    assert vault2.delete_secret("anthropic_api_key") is False
    assert vault2.list_keys() == ["openai_api_key"]

    # Wrong passphrase fails HMAC verification
    wrong = HeadlessSecretsStore(cfg_dir, passphrase="wrong-passphrase")
    with pytest.raises(ValueError, match="integrity"):
        wrong.get_secret("openai_api_key")

    # Tampering ciphertext fails HMAC verification
    env = json.loads(vault.secrets_path.read_text(encoding="utf-8"))
    env["mac_hex"] = "0" * 64
    vault.secrets_path.write_text(json.dumps(env), encoding="utf-8")
    with pytest.raises(ValueError, match="integrity"):
        vault.get_secret("openai_api_key")


def test_cli_validate_install_systemd_and_secrets_subcommands(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify top-level `validate`, `install-systemd`, and `secrets` CLI commands."""
    monkeypatch.setenv("MEDDAH_SECRETS_PASSPHRASE", "cli-test-pass")
    data_dir = tmp_path / "data"

    # meddah validate <path>
    out_val = io.StringIO()
    err_val = io.StringIO()
    rc_val = main(
        ["--data-dir", str(data_dir), "--json", "validate", str(RULES_LIGHT_PATH)],
        stdout=out_val,
        stderr=err_val,
    )
    assert rc_val == 0, err_val.getvalue()
    val_payload = cast(dict[str, object], json.loads(out_val.getvalue()))
    assert val_payload["valid"] is True

    # meddah install-systemd --output <file>
    unit_out = tmp_path / "meddah.service"
    out_sd = io.StringIO()
    err_sd = io.StringIO()
    rc_sd = main(
        [
            "--data-dir",
            str(data_dir),
            "--json",
            "install-systemd",
            "--output",
            str(unit_out),
            "--port",
            "9123",
        ],
        stdout=out_sd,
        stderr=err_sd,
    )
    assert rc_sd == 0, err_sd.getvalue()
    assert unit_out.exists()
    assert "9123" in unit_out.read_text(encoding="utf-8")

    # meddah secrets set / list / get / delete
    out_set = io.StringIO()
    rc_set = main(
        ["--data-dir", str(data_dir), "--json", "secrets", "set", "api_tok", "top-secret-val"],
        stdout=out_set,
        stderr=io.StringIO(),
    )
    assert rc_set == 0
    assert "top-secret-val" not in out_set.getvalue()

    out_list = io.StringIO()
    rc_list = main(
        ["--data-dir", str(data_dir), "--json", "secrets", "list"],
        stdout=out_list,
        stderr=io.StringIO(),
    )
    assert rc_list == 0
    assert json.loads(out_list.getvalue())["keys"] == ["api_tok"]

    out_get = io.StringIO()
    rc_get = main(
        ["--data-dir", str(data_dir), "--json", "secrets", "get", "api_tok"],
        stdout=out_get,
        stderr=io.StringIO(),
    )
    assert rc_get == 0
    assert json.loads(out_get.getvalue())["value"] == "top-secret-val"

    out_del = io.StringIO()
    rc_del = main(
        ["--data-dir", str(data_dir), "--json", "secrets", "delete", "api_tok"],
        stdout=out_del,
        stderr=io.StringIO(),
    )
    assert rc_del == 0
    assert json.loads(out_del.getvalue())["deleted"] is True
