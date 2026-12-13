"""Single-GPU VRAM Coordinator & Hardware Capability Tier Planner (ADR-0074 / ADR-0109)."""

from __future__ import annotations

from app.media.contracts import (
    GpuAllocationPlan,
    GpuInventorySpec,
    ImageBackendKind,
    TtsBackendKind,
)
from app.ruleset_vm import MeddahModuleManifest, ModuleProvides

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="gpu_resource_coordinator",
    spec_section="1.6",
    label="Single-GPU VRAM Coordinator & Hardware Tier Planner",
    requires_primitives=(),
    provides=ModuleProvides(
        commands=("gpu-check",),
        ui_panels=("hardware_tier_indicator", "vram_budget_panel"),
        schema_blocks=("GpuInventorySpec", "GpuAllocationPlan"),
    ),
    scope="session",
    ai_dependency="none",
)


def plan_gpu_allocation(
    inventory: GpuInventorySpec,
    *,
    prefer_tier_c_cloud: bool = False,
    ai_provider_configured: bool = False,
) -> GpuAllocationPlan:
    """Select hardware tier and non-contending image/TTS defaults from GPU/CPU inventory."""
    if prefer_tier_c_cloud:
        return GpuAllocationPlan(
            hardware_tier="tier_c",
            llm_hot_in_vram=False,
            default_image_backend="procedural_svg",
            default_tts_backend="piper_cpu",
            comfyui_mode="disabled",
            allow_concurrent_image_and_llm=True,
            estimated_tts_vram_mb=0,
            rationale="Tier C remote/cloud LLM configured; local GPU remains free.",
        )

    if inventory.gpu_count == 0 and not ai_provider_configured:
        tts_backend: TtsBackendKind = "piper_cpu" if inventory.cpu_cores >= 4 else "retro_mud_blip"
        return GpuAllocationPlan(
            hardware_tier="tier_a",
            llm_hot_in_vram=False,
            default_image_backend="procedural_svg",
            default_tts_backend=tts_backend,
            comfyui_mode="disabled",
            allow_concurrent_image_and_llm=False,
            estimated_tts_vram_mb=0,
            rationale="Tier A Zero-AI mode: 0 VRAM used, instant Procedural SVG + CPU/Blip audio.",
        )

    if inventory.gpu_count == 0 or inventory.vram_gb < 8.0:
        return GpuAllocationPlan(
            hardware_tier="tier_b_lite",
            llm_hot_in_vram=inventory.gpu_count > 0,
            default_image_backend="procedural_svg",
            default_tts_backend="piper_cpu",
            comfyui_mode="disabled",
            allow_concurrent_image_and_llm=False,
            estimated_tts_vram_mb=0,
            rationale=(
                "Tier B-Lite (<8GB VRAM or CPU-only LLM): preserve VRAM for quantized model; "
                "default media to Procedural SVG and CPU Piper TTS."
            ),
        )

    if inventory.gpu_count == 1 and inventory.vram_gb < 24.0:
        tts_choice: TtsBackendKind = "kokoro_low_vram" if inventory.vram_gb >= 12.0 else "piper_cpu"
        tts_vram = 200 if tts_choice == "kokoro_low_vram" else 0
        return GpuAllocationPlan(
            hardware_tier="tier_b",
            llm_hot_in_vram=True,
            default_image_backend="procedural_svg",
            default_tts_backend=tts_choice,
            comfyui_mode="on_demand_only",
            allow_concurrent_image_and_llm=False,
            estimated_tts_vram_mb=tts_vram,
            rationale=(
                "Tier B single-GPU (8-23GB VRAM): keep 7-14B LLM hot in VRAM; default to "
                "Procedural SVG + CPU/low-VRAM TTS and serialize ComfyUI on-demand only."
            ),
        )

    return GpuAllocationPlan(
        hardware_tier="tier_b",
        llm_hot_in_vram=True,
        default_image_backend="comfyui_on_demand",
        default_tts_backend="kokoro_low_vram",
        comfyui_mode="dedicated_gpu",
        allow_concurrent_image_and_llm=True,
        estimated_tts_vram_mb=200,
        rationale=(
            "Multi-GPU or >=24GB VRAM workstation: concurrent LLM + Kokoro + dedicated ComfyUI."
        ),
    )


class GpuResourceCoordinator:
    """Coordinates exclusive vs. concurrent VRAM leases so media never thrashes the Tier B LLM."""

    def __init__(
        self,
        inventory: GpuInventorySpec | None = None,
        *,
        prefer_tier_c_cloud: bool = False,
        ai_provider_configured: bool = False,
    ) -> None:
        self.inventory = inventory or GpuInventorySpec()
        self.plan = plan_gpu_allocation(
            self.inventory,
            prefer_tier_c_cloud=prefer_tier_c_cloud,
            ai_provider_configured=ai_provider_configured,
        )
        self.active_leases: dict[str, str] = {}

    def can_acquire_vram_lease(self, workload: str) -> bool:
        """Return True if workload can acquire VRAM without evicting a hot LLM."""
        if workload == "comfyui_image":
            if self.plan.comfyui_mode == "disabled":
                return False
            if (
                not self.plan.allow_concurrent_image_and_llm
                and "llm_inference" in self.active_leases
            ):
                return False
        if workload == "llm_inference" and not self.plan.allow_concurrent_image_and_llm:
            return "comfyui_image" not in self.active_leases
        return True

    def acquire_vram_lease(self, workload: str, owner_id: str) -> bool:
        """Attempt to claim a named VRAM lease deterministically."""
        if not self.can_acquire_vram_lease(workload):
            return False
        self.active_leases[workload] = owner_id
        return True

    def release_vram_lease(self, workload: str) -> None:
        """Release a previously acquired VRAM lease."""
        self.active_leases.pop(workload, None)

    def recommend_image_backend(self, *, prefer_external: bool = False) -> ImageBackendKind:
        """Return the safe non-contending image backend for current VRAM state."""
        if prefer_external and self.can_acquire_vram_lease("comfyui_image"):
            return "comfyui_on_demand"
        if prefer_external and self.plan.hardware_tier == "tier_c":
            return "cloud_api"
        return self.plan.default_image_backend

    def recommend_tts_backend(self, *, silent_subtitles: bool = False) -> TtsBackendKind:
        """Return active TTS backend honoring silent subtitle mode and GPU tier."""
        if silent_subtitles:
            return "silent_subtitle"
        return self.plan.default_tts_backend
