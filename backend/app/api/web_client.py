"""Layer-4 Unified Browser Web Client static bundle resolver & bootstrap API."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import unquote

from app.media import GpuInventorySpec, plan_gpu_allocation
from app.safety import AccessibilityProfile

DEFAULT_WEB_DIST_DIR: Path = Path(__file__).resolve().parents[3] / "desktop" / "dist"

CONTENT_TYPES: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}

BUILTIN_THEME_IDS: tuple[str, ...] = (
    "obsidian_grimdark",
    "arcane_grimoire",
    "classic_phosphor_mud",
    "cyberpunk_neon_hud",
    "astral_sci_fi_glass",
    "clean_daylight_tabletop",
)


def resolve_static_asset(dist_dir: Path, request_path: str) -> tuple[bytes, str] | None:
    """Safely resolve a static Vite build asset with strict directory traversal blocking."""
    root = dist_dir.resolve()
    if not root.is_dir():
        return None

    clean_path = unquote(request_path.split("?", 1)[0].split("#", 1)[0]).lstrip("/")
    if not clean_path:
        clean_path = "index.html"

    raw_segments = [part for part in clean_path.split("/") if part]
    if ".." in raw_segments:
        return None

    candidate = (root / clean_path).resolve()
    if not candidate.is_relative_to(root):
        return None

    if candidate.is_file():
        mime = CONTENT_TYPES.get(candidate.suffix.lower(), "application/octet-stream")
        return candidate.read_bytes(), mime

    # Fall back to SPA index.html for client routes without a missing asset extension.
    if "." not in Path(clean_path).name:
        index_file = (root / "index.html").resolve()
        if index_file.is_file() and index_file.is_relative_to(root):
            return index_file.read_bytes(), CONTENT_TYPES[".html"]

    return None


def build_web_bootstrap_payload(
    *,
    server_mode: str = "table",
    ai_provider: str = "none",
    active_campaign_id: str | None = None,
) -> dict[str, object]:
    """Build initial bootstrap JSON for both the Electron Desktop Shell and Web Client."""
    gpu_plan = plan_gpu_allocation(
        GpuInventorySpec(),
        ai_provider_configured=(ai_provider != "none"),
    )
    a11y = AccessibilityProfile()
    return {
        "protocol_version": "1.0",
        "server_mode": server_mode,
        "ai_provider": ai_provider,
        "active_campaign_id": active_campaign_id,
        "themes": list(BUILTIN_THEME_IDS),
        "default_theme": "obsidian_grimdark",
        "hardware_tier": gpu_plan.hardware_tier,
        "default_image_backend": gpu_plan.default_image_backend,
        "default_tts_backend": gpu_plan.default_tts_backend,
        "accessibility": a11y.model_dump(mode="json"),
    }
