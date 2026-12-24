"""Encrypted headless secrets store (`secrets.enc`) using Python stdlib only."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import json
import os
import secrets
from pathlib import Path

_PBKDF2_ITERATIONS = 100_000
_KEY_BYTES = 32
_SALT_BYTES = 16
_NONCE_BYTES = 16
_ENVELOPE_VERSION = 1


def _derive_keys(secret_material: bytes, salt: bytes) -> tuple[bytes, bytes]:
    """Derive distinct encryption and HMAC authentication keys via PBKDF2-HMAC-SHA256."""
    derived = hashlib.pbkdf2_hmac(
        "sha256",
        secret_material,
        salt,
        _PBKDF2_ITERATIONS,
        dklen=_KEY_BYTES * 2,
    )
    return derived[:_KEY_BYTES], derived[_KEY_BYTES:]


def _xor_ctr_keystream(enc_key: bytes, nonce: bytes, data: bytes) -> bytes:
    """Apply deterministic SHA-256 counter-mode keystream XOR encryption/decryption."""
    out = bytearray(len(data))
    counter = 0
    offset = 0
    while offset < len(data):
        block = hashlib.sha256(enc_key + nonce + counter.to_bytes(8, "big")).digest()
        chunk_len = min(len(block), len(data) - offset)
        for i in range(chunk_len):
            out[offset + i] = data[offset + i] ^ block[i]
        offset += chunk_len
        counter += 1
    return bytes(out)


def _chmod_owner_only(path: Path) -> None:
    """Restrict file permissions to owner read/write (0o600) on POSIX filesystems."""
    with contextlib.suppress(OSError):
        # Windows / virtual filesystems may not enforce POSIX mode bits.
        os.chmod(path, 0o600)


class HeadlessSecretsStore:
    """Encrypt-then-MAC JSON secret vault stored at `<config_dir>/secrets.enc` (0o600)."""

    def __init__(self, config_dir: Path, passphrase: str | None = None) -> None:
        self.config_dir = Path(config_dir)
        self.secrets_path = self.config_dir / "secrets.enc"
        self.key_file_path = self.config_dir / ".secrets.key"
        self._explicit_passphrase = passphrase

    def _resolve_secret_material(self, *, create_if_missing: bool) -> bytes:
        if self._explicit_passphrase is not None:
            return self._explicit_passphrase.encode("utf-8")
        env_pass = os.environ.get("MEDDAH_SECRETS_PASSPHRASE")
        if env_pass:
            return env_pass.encode("utf-8")
        if self.key_file_path.exists():
            return self.key_file_path.read_bytes().strip()
        if not create_if_missing:
            raise ValueError(
                "Missing secrets key file or MEDDAH_SECRETS_PASSPHRASE for existing secrets.enc."
            )
        self.config_dir.mkdir(parents=True, exist_ok=True)
        generated = secrets.token_bytes(_KEY_BYTES).hex().encode("ascii")
        self.key_file_path.write_bytes(generated)
        _chmod_owner_only(self.key_file_path)
        return generated

    def _load_all(self) -> dict[str, str]:
        if not self.secrets_path.exists():
            return {}
        raw_text = self.secrets_path.read_text(encoding="utf-8")
        envelope = json.loads(raw_text)
        if not isinstance(envelope, dict) or envelope.get("version") != _ENVELOPE_VERSION:
            raise ValueError("Unsupported or malformed secrets.enc envelope.")
        try:
            salt = base64.b64decode(str(envelope["salt_b64"]), validate=True)
            nonce = base64.b64decode(str(envelope["nonce_b64"]), validate=True)
            ciphertext = base64.b64decode(str(envelope["ciphertext_b64"]), validate=True)
            expected_mac = str(envelope["mac_hex"])
        except Exception as exc:
            raise ValueError("Malformed secrets.enc binary fields.") from exc

        material = self._resolve_secret_material(create_if_missing=False)
        enc_key, mac_key = _derive_keys(material, salt)
        computed_mac = hmac.new(mac_key, salt + nonce + ciphertext, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(computed_mac, expected_mac):
            raise ValueError("secrets.enc integrity check failed (tampered file or wrong key).")

        plaintext = _xor_ctr_keystream(enc_key, nonce, ciphertext)
        payload = json.loads(plaintext.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("Decrypted secrets.enc payload must be a JSON object.")
        return {str(k): str(v) for k, v in payload.items()}

    def _save_all(self, data: dict[str, str]) -> None:
        self.config_dir.mkdir(parents=True, exist_ok=True)
        material = self._resolve_secret_material(create_if_missing=True)
        salt = secrets.token_bytes(_SALT_BYTES)
        nonce = secrets.token_bytes(_NONCE_BYTES)
        enc_key, mac_key = _derive_keys(material, salt)
        plaintext = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ciphertext = _xor_ctr_keystream(enc_key, nonce, plaintext)
        mac_hex = hmac.new(mac_key, salt + nonce + ciphertext, hashlib.sha256).hexdigest()
        envelope = {
            "version": _ENVELOPE_VERSION,
            "salt_b64": base64.b64encode(salt).decode("ascii"),
            "nonce_b64": base64.b64encode(nonce).decode("ascii"),
            "ciphertext_b64": base64.b64encode(ciphertext).decode("ascii"),
            "mac_hex": mac_hex,
        }
        tmp_path = self.secrets_path.with_suffix(".enc.tmp")
        tmp_path.write_text(json.dumps(envelope, indent=2), encoding="utf-8")
        _chmod_owner_only(tmp_path)
        tmp_path.replace(self.secrets_path)
        _chmod_owner_only(self.secrets_path)

    def set_secret(self, key: str, value: str) -> None:
        """Encrypt and persist a secret entry under `key`."""
        clean_key = key.strip()
        if not clean_key:
            raise ValueError("Secret key must not be empty.")
        data = self._load_all()
        data[clean_key] = value
        self._save_all(data)

    def get_secret(self, key: str) -> str | None:
        """Decrypt and return the secret value for `key`, or None if absent."""
        return self._load_all().get(key.strip())

    def delete_secret(self, key: str) -> bool:
        """Remove `key` from the encrypted vault; returns True if an entry was removed."""
        clean_key = key.strip()
        data = self._load_all()
        if clean_key not in data:
            return False
        del data[clean_key]
        self._save_all(data)
        return True

    def list_keys(self) -> list[str]:
        """Return sorted secret key names without exposing secret values."""
        return sorted(self._load_all())
