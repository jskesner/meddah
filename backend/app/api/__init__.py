"""Layer-4 API and Unified Browser Web Client static bundle helpers."""

from __future__ import annotations

from app.api.web_client import (
    BUILTIN_THEME_IDS,
    CONTENT_TYPES,
    DEFAULT_WEB_DIST_DIR,
    build_web_bootstrap_payload,
    resolve_static_asset,
)

__all__ = [
    "BUILTIN_THEME_IDS",
    "CONTENT_TYPES",
    "DEFAULT_WEB_DIST_DIR",
    "build_web_bootstrap_payload",
    "resolve_static_asset",
]
