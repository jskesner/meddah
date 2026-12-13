"""Runtime AI Circuit Breaker routing Tier B/C failures seamlessly to Deterministic GM."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.agents.llm_router import LlmRequest, LlmResponse, LlmRouter
from app.ruleset_vm.module_registry import MeddahModuleManifest, ModuleProvides

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="ai_fallback_router",
    spec_section="1.3.1",
    label="Runtime AI Circuit Breaker & Zero-Stall Deterministic Failover Router",
    requires_primitives=(),
    provides=ModuleProvides(
        ui_panels=("AiFallbackStatusBadge",),
        schema_blocks=("ProviderCircuitStatus", "RoutedLlmResult"),
    ),
    scope="campaign",
    ai_dependency="none",
)

CircuitState = Literal["closed", "open", "half_open"]
FALLBACK_STATUS_BADGE = "[AI Unavailable -> Using Deterministic Engine]"


class ProviderCircuitStatus(BaseModel):
    """Per-provider circuit breaker health & logical cooldown snapshot."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: str
    state: CircuitState = "closed"
    consecutive_failures: int = 0
    cooldown_remaining_ticks: int = 0


class RoutedLlmResult(BaseModel):
    """Outcome of executing an AI request through the circuit breaker."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    response: LlmResponse
    used_deterministic_fallback: bool
    circuit_state: CircuitState
    status_badge: str = ""
    failure_reason: str = ""


class AiFallbackRouter:
    """Trips provider circuit breaker cleanly and restores automatically on recovery."""

    def __init__(
        self,
        router: LlmRouter,
        *,
        failure_threshold: int = 2,
        cooldown_ticks: int = 3,
    ) -> None:
        self._router = router
        self._failure_threshold = max(1, failure_threshold)
        self._cooldown_ticks = max(1, cooldown_ticks)
        self._circuits: dict[str, ProviderCircuitStatus] = {}

    @property
    def router(self) -> LlmRouter:
        """Return underlying LlmRouter instance."""
        return self._router

    def get_status(self, provider: str | None = None) -> ProviderCircuitStatus:
        """Inspect current circuit state for active or specified provider."""
        target = provider or self._router.config.provider
        return self._circuits.get(target, ProviderCircuitStatus(provider=target))

    def advance_tick(self, ticks: int = 1) -> None:
        """Advance logical recovery timer so opened circuits transition to half_open."""
        if ticks <= 0:
            return
        for prov, status in list(self._circuits.items()):
            if status.state == "open":
                rem = max(0, status.cooldown_remaining_ticks - ticks)
                next_state: CircuitState = "half_open" if rem == 0 else "open"
                self._circuits[prov] = status.model_copy(
                    update={"cooldown_remaining_ticks": rem, "state": next_state}
                )

    def reset_circuit(self, provider: str | None = None) -> None:
        """Manually restore provider circuit to closed."""
        target = provider or self._router.config.provider
        self._circuits[target] = ProviderCircuitStatus(provider=target)

    def generate(self, request: LlmRequest) -> RoutedLlmResult:
        """Execute LLM request or fail over immediately when Zero-AI, budgeted, or tripped."""
        cfg = self._router.config
        prov = cfg.provider
        status = self.get_status(prov)

        if cfg.tier == "tier_a_none" or prov == "none":
            resp = self._router.complete(request)
            return RoutedLlmResult(
                response=resp,
                used_deterministic_fallback=True,
                circuit_state="closed",
            )

        if status.state == "open":
            fallback_resp = LlmResponse(
                provider=prov,
                model=cfg.model,
                tier=cfg.tier,
                raw_text="",
                used_zero_ai_short_circuit=True,
                prompt_hash=request.prompt_hash,
            )
            return RoutedLlmResult(
                response=fallback_resp,
                used_deterministic_fallback=True,
                circuit_state="open",
                status_badge=FALLBACK_STATUS_BADGE,
                failure_reason="Circuit breaker open.",
            )

        try:
            resp = self._router.complete(request)
        except Exception as exc:
            fails = status.consecutive_failures + 1
            tripped = fails >= self._failure_threshold or status.state == "half_open"
            next_state: CircuitState = "open" if tripped else "closed"
            next_status = ProviderCircuitStatus(
                provider=prov,
                state=next_state,
                consecutive_failures=fails,
                cooldown_remaining_ticks=self._cooldown_ticks if tripped else 0,
            )
            self._circuits[prov] = next_status
            fallback_resp = LlmResponse(
                provider=prov,
                model=cfg.model,
                tier=cfg.tier,
                raw_text="",
                used_zero_ai_short_circuit=True,
                prompt_hash=request.prompt_hash,
            )
            return RoutedLlmResult(
                response=fallback_resp,
                used_deterministic_fallback=True,
                circuit_state=next_state,
                status_badge=FALLBACK_STATUS_BADGE if tripped else "",
                failure_reason=str(exc),
            )

        if resp.budget_blocked:
            return RoutedLlmResult(
                response=resp,
                used_deterministic_fallback=True,
                circuit_state=status.state,
                status_badge=FALLBACK_STATUS_BADGE,
                failure_reason="; ".join(resp.budget_reasons),
            )

        # Healthy response -> close/recover circuit cleanly
        self._circuits[prov] = ProviderCircuitStatus(provider=prov, state="closed")
        return RoutedLlmResult(
            response=resp,
            used_deterministic_fallback=False,
            circuit_state="closed",
        )
