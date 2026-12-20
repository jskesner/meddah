"""Unified Tier A / Tier B (Ollama) / Tier C LLM router with tolerant JSON & budget gating."""

from __future__ import annotations

import asyncio
import json
import re
import urllib.error
import urllib.request
from collections.abc import AsyncIterator
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.ruleset_vm.module_registry import MeddahModuleManifest, ModuleProvides
from app.storage.models import BudgetConfig
from app.storage.usage_ledger import UsageLedgerStore, estimate_tokens

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="llm_router",
    spec_section="1.3.1",
    label="Unified Tier A / Tier B / Tier C Grammar-Constrained LLM Router",
    requires_primitives=(),
    provides=ModuleProvides(
        schema_blocks=("LlmProviderConfig", "LlmRequest", "LlmResponse"),
    ),
    scope="campaign",
    ai_dependency="none",
)

AiTier = Literal["tier_a_none", "tier_b_local", "tier_b_lite", "tier_c_cloud"]
LlmProviderName = Literal["none", "ollama", "openai", "anthropic", "gemini"]

_ENVELOPE_TAG_RE = re.compile(
    r"<narration>(?P<narration>.*?)</narration>\s*<tool_calls_json>(?P<json>.*?)</tool_calls_json>",
    re.DOTALL | re.IGNORECASE,
)
_FENCE_JSON_RE = re.compile(r"```(?:json)?\s*(\{.*\})\s*```", re.DOTALL | re.IGNORECASE)


class LlmProviderConfig(BaseModel):
    """Runtime AI tier and model endpoint configuration (defaults to Tier A Zero-AI)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tier: AiTier = "tier_a_none"
    provider: LlmProviderName = "none"
    model: str = "qwen2.5:7b-instruct"
    base_url: str = "http://127.0.0.1:11434"
    api_key: str = ""
    temperature: float = 0.2
    timeout_seconds: float = Field(default=60.0, gt=0.0)


class LlmRequest(BaseModel):
    """Structured prompt & JSON Schema constraint payload routed to an AI backend."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    task_id: str = Field(min_length=1)
    prompt_text: str = Field(min_length=1)
    prompt_id: str = ""
    prompt_version: str = ""
    prompt_hash: str = ""
    json_schema: dict[str, object] | None = None
    session_id: str | None = None
    estimated_call_cost_usd: float = Field(default=0.0, ge=0.0)


class LlmResponse(BaseModel):
    """Normalized LLM output with parsed structured payload & provenance metadata."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: LlmProviderName
    model: str
    tier: AiTier
    raw_text: str
    narration_text: str = ""
    parsed_json: dict[str, object] | None = None
    used_zero_ai_short_circuit: bool = False
    budget_blocked: bool = False
    budget_reasons: tuple[str, ...] = ()
    prompt_tokens: int = 0
    completion_tokens: int = 0
    prompt_hash: str = ""


class LlmTransport(Protocol):
    """Callable transport protocol enabling offline mocks and live Ollama/Cloud adapters."""

    def complete(self, config: LlmProviderConfig, request: LlmRequest) -> str:
        """Execute completion call returning raw text or JSON envelope."""
        ...


def parse_tolerant_json_envelope(raw_text: str) -> tuple[str, dict[str, object] | None]:
    """Parse raw JSON, fenced JSON, or <narration>+<tool_calls_json> envelopes safely (ADR-0109)."""
    stripped = raw_text.strip()
    if not stripped:
        return "", None

    env_match = _ENVELOPE_TAG_RE.search(stripped)
    if env_match is not None:
        narration = env_match.group("narration").strip()
        json_raw = env_match.group("json").strip()
        try:
            loaded = json.loads(json_raw)
            if isinstance(loaded, dict):
                return narration, loaded
        except json.JSONDecodeError:
            return narration, None

    if stripped.startswith("{"):
        try:
            loaded = json.loads(stripped)
            if isinstance(loaded, dict):
                narration_val = loaded.get("narration")
                return (
                    str(narration_val) if isinstance(narration_val, str) else "",
                    loaded,
                )
        except json.JSONDecodeError:
            pass

    fence_match = _FENCE_JSON_RE.search(stripped)
    if fence_match is not None:
        candidate = fence_match.group(1).strip()
        before = stripped[: fence_match.start()].strip()
        try:
            loaded = json.loads(candidate)
            if isinstance(loaded, dict):
                return before, loaded
        except json.JSONDecodeError:
            pass

    # Best-effort brace slice recovery
    first_brace = stripped.find("{")
    last_brace = stripped.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        candidate = stripped[first_brace : last_brace + 1]
        prefix = stripped[:first_brace].strip()
        try:
            loaded = json.loads(candidate)
            if isinstance(loaded, dict):
                return prefix, loaded
        except json.JSONDecodeError:
            return stripped, None

    return stripped, None


class OllamaHttpTransport:
    """Zero-dependency HTTP client for Tier-B local Ollama with grammar JSON constraints."""

    def complete(self, config: LlmProviderConfig, request: LlmRequest) -> str:
        """Execute POST /api/generate against a configured local Ollama server."""
        payload: dict[str, object] = {
            "model": config.model,
            "prompt": request.prompt_text,
            "stream": False,
            "options": {"temperature": config.temperature},
        }
        if request.json_schema is not None:
            payload["format"] = request.json_schema

        url = f"{config.base_url.rstrip('/')}/api/generate"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=config.timeout_seconds) as resp:
                raw_bytes = resp.read().decode("utf-8")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise RuntimeError(f"Ollama transport error: {exc}") from exc

        parsed = json.loads(raw_bytes)
        if not isinstance(parsed, dict):
            raise RuntimeError("Invalid JSON response from Ollama /api/generate.")
        return str(parsed.get("response", ""))


class OpenAiHttpTransport:
    """Zero-dependency HTTP client for Tier-C OpenAI-compatible Chat Completions."""

    def complete(self, config: LlmProviderConfig, request: LlmRequest) -> str:
        """Execute POST /chat/completions against an OpenAI-compatible endpoint."""
        base = config.base_url.rstrip("/")
        if base.endswith("11434") or not base:
            base = "https://api.openai.com/v1"
        url = f"{base}/chat/completions"
        payload: dict[str, object] = {
            "model": config.model,
            "messages": [{"role": "user", "content": request.prompt_text}],
            "temperature": config.temperature,
        }
        if request.json_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "meddah_turn", "schema": request.json_schema},
            }
        headers = {"Content-Type": "application/json"}
        if config.api_key:
            headers["Authorization"] = f"Bearer {config.api_key}"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=config.timeout_seconds) as resp:
                raw_bytes = resp.read().decode("utf-8")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise RuntimeError(f"OpenAI transport error: {exc}") from exc
        parsed = json.loads(raw_bytes)
        choices = parsed.get("choices") if isinstance(parsed, dict) else None
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            msg = choices[0].get("message")
            if isinstance(msg, dict):
                return str(msg.get("content", ""))
        raise RuntimeError("Invalid JSON response from OpenAI /chat/completions.")


class AnthropicHttpTransport:
    """Zero-dependency HTTP client for Tier-C Anthropic Messages API."""

    def complete(self, config: LlmProviderConfig, request: LlmRequest) -> str:
        """Execute POST /v1/messages against Anthropic Messages endpoint."""
        base = config.base_url.rstrip("/")
        if base.endswith("11434") or not base:
            base = "https://api.anthropic.com"
        url = f"{base}/v1/messages"
        prompt_text = request.prompt_text
        if request.json_schema is not None:
            schema_txt = json.dumps(request.json_schema, sort_keys=True)
            prompt_text = (
                f"{prompt_text}\n\nRespond ONLY with valid JSON matching schema:\n{schema_txt}"
            )
        payload: dict[str, object] = {
            "model": config.model,
            "max_tokens": 1024,
            "temperature": config.temperature,
            "messages": [{"role": "user", "content": prompt_text}],
        }
        headers = {
            "Content-Type": "application/json",
            "anthropic-version": "2023-06-01",
        }
        if config.api_key:
            headers["x-api-key"] = config.api_key
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=config.timeout_seconds) as resp:
                raw_bytes = resp.read().decode("utf-8")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise RuntimeError(f"Anthropic transport error: {exc}") from exc
        parsed = json.loads(raw_bytes)
        content = parsed.get("content") if isinstance(parsed, dict) else None
        if isinstance(content, list) and content and isinstance(content[0], dict):
            return str(content[0].get("text", ""))
        raise RuntimeError("Invalid JSON response from Anthropic /v1/messages.")


class GeminiHttpTransport:
    """Zero-dependency HTTP client for Tier-C Google Gemini generateContent API."""

    def complete(self, config: LlmProviderConfig, request: LlmRequest) -> str:
        """Execute POST generateContent against Google Gemini REST endpoint."""
        base = config.base_url.rstrip("/")
        if base.endswith("11434") or not base:
            base = "https://generativelanguage.googleapis.com/v1beta"
        url = f"{base}/models/{config.model}:generateContent"
        if config.api_key:
            url = f"{url}?key={config.api_key}"
        prompt_text = request.prompt_text
        gen_cfg: dict[str, object] = {"temperature": config.temperature}
        if request.json_schema is not None:
            gen_cfg["responseMimeType"] = "application/json"
            schema_txt = json.dumps(request.json_schema, sort_keys=True)
            prompt_text = (
                f"{prompt_text}\n\nRespond ONLY with valid JSON matching schema:\n{schema_txt}"
            )
        payload: dict[str, object] = {
            "contents": [{"parts": [{"text": prompt_text}]}],
            "generationConfig": gen_cfg,
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=config.timeout_seconds) as resp:
                raw_bytes = resp.read().decode("utf-8")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise RuntimeError(f"Gemini transport error: {exc}") from exc
        parsed = json.loads(raw_bytes)
        cands = parsed.get("candidates") if isinstance(parsed, dict) else None
        if isinstance(cands, list) and cands and isinstance(cands[0], dict):
            content = cands[0].get("content")
            if isinstance(content, dict):
                parts = content.get("parts")
                if isinstance(parts, list) and parts and isinstance(parts[0], dict):
                    return str(parts[0].get("text", ""))
        raise RuntimeError("Invalid JSON response from Gemini generateContent.")


class MultiProviderHttpTransport:
    """Dispatches Tier B Ollama and Tier C Cloud providers transparently by config.provider."""

    def __init__(self) -> None:
        self._ollama = OllamaHttpTransport()
        self._openai = OpenAiHttpTransport()
        self._anthropic = AnthropicHttpTransport()
        self._gemini = GeminiHttpTransport()

    def complete(self, config: LlmProviderConfig, request: LlmRequest) -> str:
        """Route request to the matching Tier B/C provider transport."""
        if config.provider == "openai":
            return self._openai.complete(config, request)
        if config.provider == "anthropic":
            return self._anthropic.complete(config, request)
        if config.provider == "gemini":
            return self._gemini.complete(config, request)
        return self._ollama.complete(config, request)


class LlmRouter:
    """Routes Tier A / B / C AI calls with UsageLedger budget enforcement & provenance."""

    def __init__(
        self,
        config: LlmProviderConfig | None = None,
        *,
        transport: LlmTransport | None = None,
        usage_ledger: UsageLedgerStore | None = None,
        budget_config: BudgetConfig | None = None,
    ) -> None:
        self._config = config or LlmProviderConfig()
        self._transport: LlmTransport = transport or MultiProviderHttpTransport()
        self._usage_ledger = usage_ledger
        self._budget_config = budget_config

    @property
    def config(self) -> LlmProviderConfig:
        """Return active provider tier & endpoint configuration."""
        return self._config

    @property
    def budget_config(self) -> BudgetConfig | None:
        """Return active UsageLedger budget cap config, if any."""
        return self._budget_config

    def set_config(self, config: LlmProviderConfig) -> None:
        """Hot-swap AI provider configuration cleanly mid-campaign."""
        self._config = config

    def set_budget_config(self, budget_config: BudgetConfig | None) -> None:
        """Update UsageLedger budget gate configuration mid-campaign."""
        self._budget_config = budget_config

    def complete(self, request: LlmRequest) -> LlmResponse:
        """Execute completion or cleanly short-circuit in Tier A / budget-blocked mode."""
        if self._config.tier == "tier_a_none" or self._config.provider == "none":
            return LlmResponse(
                provider="none",
                model="deterministic-tier-a",
                tier="tier_a_none",
                raw_text="",
                used_zero_ai_short_circuit=True,
                prompt_hash=request.prompt_hash,
            )

        if self._usage_ledger is not None and self._budget_config is not None:
            chk = self._usage_ledger.check_budget(
                self._budget_config,
                category="llm",
                estimated_call_cost_usd=request.estimated_call_cost_usd,
                session_id=request.session_id,
            )
            if not chk.allowed:
                return LlmResponse(
                    provider=self._config.provider,
                    model=self._config.model,
                    tier=self._config.tier,
                    raw_text="",
                    budget_blocked=True,
                    budget_reasons=chk.reasons,
                    prompt_hash=request.prompt_hash,
                )

        raw_out = self._transport.complete(self._config, request)
        narration, parsed_json = parse_tolerant_json_envelope(raw_out)
        p_tok = estimate_tokens(request.prompt_text)
        c_tok = estimate_tokens(raw_out)

        if self._usage_ledger is not None:
            self._usage_ledger.record_call(
                provider=self._config.provider,
                model=self._config.model,
                category="llm",
                task_id=request.task_id,
                session_id=request.session_id or "default",
                prompt_text=request.prompt_text,
                completion_text=raw_out,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                is_local=(self._config.tier in {"tier_b_local", "tier_b_lite"}),
            )

        return LlmResponse(
            provider=self._config.provider,
            model=self._config.model,
            tier=self._config.tier,
            raw_text=raw_out,
            narration_text=narration,
            parsed_json=parsed_json,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            prompt_hash=request.prompt_hash,
        )

    async def acomplete(self, request: LlmRequest) -> LlmResponse:
        """Execute completion off the asyncio event loop so async callers stay non-blocking."""
        return await asyncio.to_thread(self.complete, request)

    async def astream(self, request: LlmRequest) -> AsyncIterator[str]:
        """Stream completion chunks asynchronously while honoring Tier A & budget gating."""
        resp = await self.acomplete(request)
        if resp.used_zero_ai_short_circuit or resp.budget_blocked:
            return
        text = resp.narration_text or resp.raw_text
        if not text:
            return
        tokens = text.split(" ")
        for idx, tok in enumerate(tokens):
            yield tok if idx == 0 else f" {tok}"
