"""One-click external tunnel subprocess lifecycle manager (Phase 5A / ADR-0095)."""

from __future__ import annotations

import contextlib
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from typing import Protocol

from app.multiplayer import TunnelProvider

_URL_RE = re.compile(r"https://[A-Za-z0-9._-]+(?:\.[A-Za-z0-9._-]+)+(?:/[^\s\"'<>]*)?")


class TunnelProcessLike(Protocol):
    """Minimal subprocess protocol supported by real Popen and test doubles."""

    @property
    def pid(self) -> int: ...

    @property
    def stdout(self) -> object: ...

    @property
    def stderr(self) -> object: ...

    def poll(self) -> int | None: ...

    def terminate(self) -> None: ...

    def kill(self) -> None: ...

    def wait(self, timeout: float | None = None) -> int: ...


TunnelSpawner = Callable[[Sequence[str]], TunnelProcessLike]


def _default_spawner(argv: Sequence[str]) -> TunnelProcessLike:
    proc = subprocess.Popen(
        list(argv),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    return proc


class TunnelProcessManager:
    """Manages optional `cloudflared` or custom reverse-tunnel processes."""

    def __init__(
        self,
        *,
        spawner: TunnelSpawner | None = None,
        startup_timeout_seconds: float = 2.0,
    ) -> None:
        self._spawner = spawner
        self._startup_timeout_seconds = max(0.05, startup_timeout_seconds)
        self._proc: TunnelProcessLike | None = None
        self._provider: TunnelProvider = "none"
        self._public_url: str | None = None
        self._last_error: str | None = None
        self._status: str = "stopped"

    def status(self) -> dict[str, object]:
        """Return non-blocking live status of the managed tunnel subprocess."""
        if self._proc is not None and self._proc.poll() is not None:
            self._status = "stopped"
            self._proc = None
        return {
            "status": self._status,
            "provider": self._provider,
            "public_url": self._public_url,
            "pid": self._proc.pid if self._proc is not None else None,
            "error": self._last_error,
        }

    def start(
        self,
        provider: TunnelProvider,
        *,
        local_host: str = "127.0.0.1",
        local_port: int = 8765,
        custom_command: Sequence[str] | None = None,
        public_url_override: str | None = None,
    ) -> dict[str, object]:
        """Start (or restart) a 1-click tunnel process and capture its public HTTPS URL."""
        self.stop()
        if provider == "none":
            self._provider = "none"
            self._status = "stopped"
            self._public_url = None
            self._last_error = None
            return self.status()

        if custom_command:
            argv = [str(part) for part in custom_command if str(part).strip()]
        elif provider == "cloudflare_tunnel":
            exe = shutil.which("cloudflared")
            if exe is None and self._spawner is None:
                self._provider = provider
                self._status = "error"
                self._public_url = None
                self._last_error = (
                    "cloudflared binary not found in PATH; install cloudflared or set Public URL."
                )
                return self.status()
            argv = [
                exe or "cloudflared",
                "tunnel",
                "--no-autoupdate",
                "--url",
                f"http://{local_host}:{local_port}",
            ]
        else:
            if self._spawner is None:
                self._provider = provider
                self._status = "error"
                self._public_url = None
                self._last_error = "Custom tunnel provider requires custom_command arguments."
                return self.status()
            argv = ["custom-tunnel", f"http://{local_host}:{local_port}"]

        spawner = self._spawner or _default_spawner
        try:
            proc = spawner(argv)
        except OSError as exc:
            self._provider = provider
            self._status = "error"
            self._public_url = None
            self._last_error = str(exc)
            return self.status()

        self._proc = proc
        self._provider = provider
        self._last_error = None
        detected_url = (
            public_url_override.strip()
            if isinstance(public_url_override, str) and public_url_override.strip()
            else self._sniff_public_url(proc)
        )
        self._public_url = detected_url
        self._status = "running" if proc.poll() is None else "error"
        if self._status == "error" and not self._last_error:
            self._last_error = "Tunnel process exited immediately."
        return self.status()

    def _sniff_public_url(self, proc: TunnelProcessLike) -> str | None:
        found: list[str] = []

        def _scan_stream(stream: object) -> None:
            readline = getattr(stream, "readline", None)
            if not callable(readline):
                return
            for _ in range(40):
                line = readline()
                if not line:
                    break
                text = (
                    line.decode("utf-8", errors="ignore")
                    if isinstance(line, (bytes, bytearray))
                    else str(line)
                )
                match = _URL_RE.search(text)
                if match:
                    found.append(match.group(0).rstrip("/"))
                    return

        threads: list[threading.Thread] = []
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                t = threading.Thread(target=_scan_stream, args=(stream,), daemon=True)
                t.start()
                threads.append(t)

        deadline = time.monotonic() + self._startup_timeout_seconds
        while time.monotonic() < deadline and not found:
            if proc.poll() is not None and all(not t.is_alive() for t in threads):
                break
            time.sleep(0.02)

        for t in threads:
            t.join(timeout=0.05)
        return found[0] if found else None

    def stop(self) -> dict[str, object]:
        """Gracefully terminate any active managed tunnel subprocess."""
        proc = self._proc
        if proc is not None:
            with contextlib.suppress(Exception):
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.5)
                    except Exception:
                        proc.kill()
                        proc.wait(timeout=1.0)
        self._proc = None
        self._status = "stopped"
        self._public_url = None
        self._last_error = None
        return self.status()
