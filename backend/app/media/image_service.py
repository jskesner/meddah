"""Deterministic Procedural SVG Portraits/Heraldry/Scene Cards & Media Cache (ADR-0062/0109)."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path
from xml.sax.saxutils import escape

from app.media.contracts import (
    MediaAssetKind,
    MediaAssetStatus,
    MediaBudgetPolicy,
    MediaCacheRecord,
    PortraitSpec,
    PromptSafetyFilter,
    SceneCardSpec,
)
from app.media.gpu_resource_coordinator import GpuResourceCoordinator
from app.ruleset_vm import DeterministicRngStream, MeddahModuleManifest, ModuleProvides

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="media_image_service",
    spec_section="1.6",
    label="Procedural SVG Portraits, Heraldry & Progressive Image Service",
    requires_primitives=(),
    provides=ModuleProvides(
        ui_panels=("portrait_compositor_svg", "scene_atmosphere_card"),
        schema_blocks=("MediaCacheRecord", "PortraitSpec", "SceneCardSpec"),
    ),
    scope="campaign",
    ai_dependency="none",
)

_PALETTES: tuple[tuple[str, str, str], ...] = (
    ("#1e293b", "#f59e0b", "#cbd5e1"),
    ("#2d1b36", "#e11d48", "#f1f5f9"),
    ("#132a13", "#84cc16", "#ecfccb"),
    ("#0f172a", "#38bdf8", "#e0f2fe"),
    ("#3b1d12", "#fb923c", "#ffedd5"),
)

_VITALITY_RING: dict[str, str] = {
    "healthy": "#22c55e",
    "bloodied": "#eab308",
    "critical": "#ef4444",
    "dead": "#64748b",
}

_TIME_GRADIENTS: dict[str, tuple[str, str]] = {
    "dawn": ("#312e81", "#f97316"),
    "day": ("#0284c7", "#bae6fd"),
    "dusk": ("#4c1d95", "#be123c"),
    "night": ("#020617", "#1e1b4b"),
    "deep_indoor": ("#09090b", "#27272a"),
}

_BIOME_TINT: dict[str, str] = {
    "stone_crypt": "#475569",
    "forest": "#14532d",
    "tavern": "#78350f",
    "desert": "#b45309",
    "glacier": "#0369a1",
    "neon_grid": "#701a75",
}


def render_procedural_portrait_svg(spec: PortraitSpec) -> str:
    """Deterministically generate a crisp, XSS-safe layered SVG portrait (0ms, 0 VRAM)."""
    rng = DeterministicRngStream(seed=spec.seed, stream_name=f"portrait:{spec.entity_id}")
    bg, accent, fg = _PALETTES[rng.randint(0, len(_PALETTES) - 1)]
    if spec.accent_color and spec.accent_color.startswith("#"):
        accent = spec.accent_color
    ring = _VITALITY_RING[spec.vitality_state]
    shape_variant = rng.randint(0, 2)
    initial = escape(spec.display_name.strip()[:1].upper() or "?")
    title_text = escape(spec.display_name)
    arch_text = escape(spec.archetype_tag)
    cond_badges = "".join(
        f'<circle cx="{28 + idx * 14}" cy="112" r="4" fill="{accent}" opacity="0.85" />'
        for idx, _ in enumerate(spec.condition_tags[:5])
    )
    crest = (
        f'<polygon points="64,18 92,42 82,78 46,78 36,42" fill="{accent}" opacity="0.28" />'
        if shape_variant == 1
        else f'<circle cx="64" cy="48" r="24" fill="{accent}" opacity="0.28" />'
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" '
        'width="128" height="128" role="img">'
        f"<title>{title_text} ({arch_text})</title>"
        f'<rect width="128" height="128" rx="16" fill="{bg}" />'
        f'<circle cx="64" cy="64" r="56" fill="none" stroke="{ring}" stroke-width="5" />'
        f"{crest}"
        '<path d="M32 106 C32 82, 96 82, 96 106 Z" '
        f'fill="{fg}" opacity="0.22" />'
        f'<text x="64" y="57" text-anchor="middle" font-family="sans-serif" '
        f'font-size="28" font-weight="bold" fill="{fg}">{initial}</text>'
        f"{cond_badges}"
        "</svg>"
    )


def render_faction_heraldry_svg(
    faction_id: str,
    faction_name: str,
    *,
    seed: str = "meddah",
) -> str:
    """Deterministically generate a layered SVG faction heraldry crest without external assets."""
    rng = DeterministicRngStream(seed=seed, stream_name=f"heraldry:{faction_id}")
    bg, accent, fg = _PALETTES[rng.randint(0, len(_PALETTES) - 1)]
    initial = escape(faction_name.strip()[:2].upper() or "MD")
    escaped_name = escape(faction_name)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" '
        'width="128" height="128" role="img">'
        f"<title>{escaped_name}</title>"
        f'<rect width="128" height="128" fill="{bg}" />'
        '<path d="M24 20 H104 V68 C104 94, 64 114, 64 114 C64 114, 24 94, 24 68 Z" '
        f'fill="{accent}" stroke="{fg}" stroke-width="4" />'
        f'<text x="64" y="70" text-anchor="middle" font-family="serif" '
        f'font-size="24" font-weight="bold" fill="{bg}">{initial}</text>'
        "</svg>"
    )


def render_biome_scene_card_svg(spec: SceneCardSpec) -> str:
    """Deterministically render a biome-gradient atmospheric scene card tinted by time/weather."""
    top_c, bottom_c = _TIME_GRADIENTS.get(spec.time_of_day, _TIME_GRADIENTS["dusk"])
    biome_fill = _BIOME_TINT.get(spec.biome, "#334155")
    title = escape(spec.title)
    subtitle = escape(f"{spec.biome} · {spec.season} · {spec.time_of_day} · {spec.weather}")
    grad_id = escape(f"sky_{spec.scene_id}")
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 240" '
        'width="640" height="240" role="img">'
        f"<title>{title}</title>"
        "<defs>"
        f'<linearGradient id="{grad_id}" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0%" stop-color="{top_c}" />'
        f'<stop offset="100%" stop-color="{bottom_c}" />'
        "</linearGradient>"
        "</defs>"
        f'<rect width="640" height="240" fill="url(#{grad_id})" />'
        f'<path d="M0 165 L140 128 L310 154 L490 118 L640 148 V240 H0 Z" '
        f'fill="{biome_fill}" opacity="0.82" />'
        '<text x="28" y="200" font-family="sans-serif" font-size="22" '
        f'font-weight="bold" fill="#f8fafc">{title}</text>'
        '<text x="28" y="224" font-family="sans-serif" font-size="13" '
        f'fill="#cbd5e1">{subtitle}</text>'
        "</svg>"
    )


class ContentAddressedMediaCache:
    """SHA-256 content-addressed local campaign media cache with session size/cost caps."""

    def __init__(
        self,
        *,
        cache_dir: Path | None = None,
        budget: MediaBudgetPolicy | None = None,
    ) -> None:
        self.cache_dir = cache_dir
        self.budget = budget or MediaBudgetPolicy()
        self.bytes_written = 0
        self.cost_spent_usd = 0.0
        self.records: dict[str, MediaCacheRecord] = {}
        self._memory_blobs: dict[str, bytes] = {}

    def can_spend(self, byte_size: int, cost_usd: float) -> bool:
        """Check session byte & dollar budgets prior to writing or calling external providers."""
        within_bytes = (self.bytes_written + byte_size) <= self.budget.max_session_bytes
        within_cost = (self.cost_spent_usd + cost_usd) <= self.budget.max_session_cost_usd + 1e-9
        return within_bytes and within_cost

    def put(
        self,
        asset_id: str,
        data: bytes,
        *,
        kind: MediaAssetKind,
        mime_type: str,
        provider_used: str,
        status: MediaAssetStatus = "ready",
        safety_rewritten: bool = False,
        cost_usd: float = 0.0,
    ) -> MediaCacheRecord:
        """Persist media payload under its SHA-256 digest while enforcing budget caps."""
        if not self.can_spend(len(data), cost_usd):
            raise RuntimeError("Session media byte or cost budget exceeded.")
        digest = hashlib.sha256(data).hexdigest()
        cache_path_str: str | None = None
        if self.cache_dir is not None:
            target_dir = self.cache_dir / "media"
            target_dir.mkdir(parents=True, exist_ok=True)
            ext = "svg" if "svg" in mime_type else "bin"
            target_file = target_dir / f"{digest}.{ext}"
            target_file.write_bytes(data)
            cache_path_str = str(target_file)
        else:
            self._memory_blobs[digest] = data

        self.bytes_written += len(data)
        self.cost_spent_usd += max(0.0, cost_usd)
        rec = MediaCacheRecord(
            asset_id=asset_id,
            sha256_hex=digest,
            kind=kind,
            mime_type=mime_type,
            byte_size=len(data),
            cache_path=cache_path_str,
            status=status,
            provider_used=provider_used,
            safety_rewritten=safety_rewritten,
        )
        self.records[asset_id] = rec
        return rec

    def get_bytes(self, sha256_hex: str) -> bytes | None:
        """Retrieve cached media bytes by content SHA-256."""
        if self.cache_dir is not None:
            for ext in ("svg", "bin"):
                candidate = self.cache_dir / "media" / f"{sha256_hex}.{ext}"
                if candidate.is_file():
                    return candidate.read_bytes()
            return None
        return self._memory_blobs.get(sha256_hex)


class ImageService:
    """Non-blocking progressive media service defaulting to deterministic Procedural SVGs."""

    def __init__(
        self,
        coordinator: GpuResourceCoordinator | None = None,
        cache: ContentAddressedMediaCache | None = None,
        *,
        prompt_filter: PromptSafetyFilter | None = None,
    ) -> None:
        self.coordinator = coordinator or GpuResourceCoordinator()
        self.cache = cache or ContentAddressedMediaCache()
        self.prompt_filter = prompt_filter

    def _screen_prompt(self, raw_text: str) -> tuple[bool, str]:
        if self.prompt_filter is None:
            return True, raw_text
        outcome = self.prompt_filter(raw_text)
        return outcome.allowed, outcome.output_text

    def generate_portrait(
        self,
        spec: PortraitSpec,
        *,
        external_provider_fn: Callable[[PortraitSpec], tuple[bytes, str, float]] | None = None,
        defer_external: bool = False,
    ) -> MediaCacheRecord:
        """Return a Procedural SVG portrait immediately or progressively wrap external providers."""
        prompt_allowed, safe_name = self._screen_prompt(spec.display_name)
        effective_spec = (
            spec.model_copy(update={"display_name": safe_name}) if not prompt_allowed else spec
        )
        svg_bytes = render_procedural_portrait_svg(effective_spec).encode("utf-8")

        if external_provider_fn is None or not prompt_allowed:
            return self.cache.put(
                f"portrait:{spec.entity_id}",
                svg_bytes,
                kind="portrait_svg",
                mime_type="image/svg+xml",
                provider_used="procedural_svg",
                status="blocked_by_safety" if not prompt_allowed else "ready",
                safety_rewritten=not prompt_allowed,
            )

        if defer_external and self.cache.budget.placeholder_while_generating:
            return self.cache.put(
                f"portrait:{spec.entity_id}",
                svg_bytes,
                kind="portrait_svg",
                mime_type="image/svg+xml",
                provider_used="procedural_svg",
                status="generating",
            )

        if self.cache.budget.allow_external_providers and self.coordinator.can_acquire_vram_lease(
            "comfyui_image"
        ):
            self.coordinator.acquire_vram_lease("comfyui_image", spec.entity_id)
            try:
                raw_bytes, mime_type, cost_usd = external_provider_fn(effective_spec)
                if self.cache.can_spend(len(raw_bytes), cost_usd):
                    return self.cache.put(
                        f"portrait:{spec.entity_id}",
                        raw_bytes,
                        kind="image_raster",
                        mime_type=mime_type,
                        provider_used="external_image",
                        status="ready",
                        cost_usd=cost_usd,
                    )
            finally:
                self.coordinator.release_vram_lease("comfyui_image")

        return self.cache.put(
            f"portrait:{spec.entity_id}",
            svg_bytes,
            kind="portrait_svg",
            mime_type="image/svg+xml",
            provider_used="procedural_svg",
            status="fallback",
        )

    def generate_heraldry(
        self,
        faction_id: str,
        faction_name: str,
        *,
        seed: str = "meddah",
    ) -> MediaCacheRecord:
        """Render and cache deterministic procedural SVG faction heraldry."""
        allowed, safe_name = self._screen_prompt(faction_name)
        svg_bytes = render_faction_heraldry_svg(
            faction_id, safe_name if not allowed else faction_name, seed=seed
        ).encode("utf-8")
        return self.cache.put(
            f"heraldry:{faction_id}",
            svg_bytes,
            kind="heraldry_svg",
            mime_type="image/svg+xml",
            provider_used="procedural_svg",
            status="blocked_by_safety" if not allowed else "ready",
            safety_rewritten=not allowed,
        )

    def generate_scene_card(
        self,
        spec: SceneCardSpec,
        *,
        external_provider_fn: Callable[[SceneCardSpec], tuple[bytes, str, float]] | None = None,
        defer_external: bool = False,
    ) -> MediaCacheRecord:
        """Generate a biome/season/time-of-day atmospheric scene card with safety screening."""
        probe_text = spec.prompt_override or f"{spec.title} {spec.biome} {spec.weather}"
        allowed, safe_text = self._screen_prompt(probe_text)
        eff_spec = (
            spec.model_copy(update={"title": safe_text, "prompt_override": None})
            if not allowed
            else spec
        )
        svg_bytes = render_biome_scene_card_svg(eff_spec).encode("utf-8")

        if external_provider_fn is None or not allowed:
            return self.cache.put(
                f"scene_card:{spec.scene_id}",
                svg_bytes,
                kind="scene_card_svg",
                mime_type="image/svg+xml",
                provider_used="procedural_svg",
                status="blocked_by_safety" if not allowed else "ready",
                safety_rewritten=not allowed,
            )

        if defer_external and self.cache.budget.placeholder_while_generating:
            return self.cache.put(
                f"scene_card:{spec.scene_id}",
                svg_bytes,
                kind="scene_card_svg",
                mime_type="image/svg+xml",
                provider_used="procedural_svg",
                status="generating",
            )

        if self.cache.budget.allow_external_providers and self.coordinator.can_acquire_vram_lease(
            "comfyui_image"
        ):
            self.coordinator.acquire_vram_lease("comfyui_image", spec.scene_id)
            try:
                raw_bytes, mime_type, cost_usd = external_provider_fn(eff_spec)
                if self.cache.can_spend(len(raw_bytes), cost_usd):
                    return self.cache.put(
                        f"scene_card:{spec.scene_id}",
                        raw_bytes,
                        kind="image_raster",
                        mime_type=mime_type,
                        provider_used="external_image",
                        status="ready",
                        cost_usd=cost_usd,
                    )
            finally:
                self.coordinator.release_vram_lease("comfyui_image")

        return self.cache.put(
            f"scene_card:{spec.scene_id}",
            svg_bytes,
            kind="scene_card_svg",
            mime_type="image/svg+xml",
            provider_used="procedural_svg",
            status="fallback",
        )
