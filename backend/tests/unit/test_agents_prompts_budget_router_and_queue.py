"""Unit tests for PromptLibrary, ContextBudget, LlmRouter, LocalLlmQueue & AiFallbackRouter."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.agents import (
    FALLBACK_STATUS_BADGE,
    AiFallbackRouter,
    ContextBudgetConfig,
    ContextSectionInput,
    LlmProviderConfig,
    LlmRequest,
    LlmRouter,
    LocalLlmQueue,
    PromptLibrary,
    assemble_micro_prompt,
    parse_tolerant_json_envelope,
)
from app.storage import BudgetConfig, UsageLedgerStore


class _SequenceTransport:
    """Deterministic stub transport simulating Tier B Ollama outputs and outages."""

    def __init__(self, responses: list[object]) -> None:
        self._responses = list(responses)
        self.calls: list[LlmRequest] = []

    def complete(self, config: LlmProviderConfig, request: LlmRequest) -> str:
        _ = config
        self.calls.append(request)
        if not self._responses:
            return "{}"
        nxt = self._responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return str(nxt)


@pytest.mark.zero_ai
def test_prompt_library_and_context_budget(tmp_path: Path) -> None:
    """Verify prompt validation, hash provenance, user override diff/reset & 40/25/20/15 clamp."""
    override_dir = tmp_path / "user_prompts"
    lib = PromptLibrary(user_overrides_dir=override_dir)
    templates = lib.list_templates()
    ids = {t.prompt_id for t in templates}
    assert {"scene_narration", "tool_proposal", "npc_roleplay", "session_recap"} <= ids

    rendered = lib.render(
        "scene_narration",
        {
            "scene_stamp": "[Day 1 | Dusk | Clear]",
            "setting_stamp": "[Era: Medieval Fantasy]",
            "room_name": "Ashfall Courtyard",
            "room_description": "Cracked flagstones ring a dry well.",
            "visible_entities": "Mara, Vane",
        },
        model_family="qwen2.5",
    )
    assert rendered.prompt_id == "scene_narration"
    assert len(rendered.prompt_hash) == 64
    assert "Model Directive" in rendered.rendered_text

    # Missing variable raises clear ValueError
    with pytest.raises(ValueError, match="missing required variables"):
        lib.render("scene_narration", {"scene_stamp": "x"})

    # Token overflow raises ValueError
    with pytest.raises(ValueError, match="exceeds max_tokens"):
        lib.render(
            "scene_narration",
            {
                "scene_stamp": "x",
                "setting_stamp": "y",
                "room_name": "z",
                "room_description": "word " * 2000,
                "visible_entities": "Mara",
            },
        )

    # User override save, diff, and reset
    custom_md = (
        "---\n"
        "id: scene_narration\n"
        "version: 1.0.1\n"
        "required_variables:\n"
        "  - scene_stamp\n"
        "  - setting_stamp\n"
        "  - room_name\n"
        "  - room_description\n"
        "  - visible_entities\n"
        "max_tokens: 1024\n"
        "---\n"
        "CUSTOM {{scene_stamp}} {{setting_stamp}} {{room_name}} "
        "{{room_description}} {{visible_entities}}\n"
    )
    saved = lib.save_user_override("scene_narration", custom_md)
    assert saved.is_user_override is True
    assert "CUSTOM" in lib.diff_user_override("scene_narration")
    assert lib.reset_user_override("scene_narration") is True
    assert lib.get_template("scene_narration").is_user_override is False

    # Context budget clamps large inputs within budget limit (4096 - 512 = 3584)
    micro = assemble_micro_prompt(
        ContextSectionInput(
            scene_text="hall " * 3000,
            chronology_stamp="[Date: Highsun 4 | Clear]",
            setting_stamp="[Transit: Wooden Cart]",
            canonical_facts=tuple(f"Fact #{i}: Mara allied with Harbor Guild." for i in range(60)),
            deed_summaries=tuple(f"Deed #{i}: Cleared east gate." for i in range(60)),
            rules_slice="attack_rule: roll polyhedral + might vs defense. " * 200,
        ),
        ContextBudgetConfig(max_total_tokens=1024, reserve_output_tokens=256),
    )
    assert micro.within_budget is True
    assert micro.total_tokens <= 768
    assert len(micro.truncated_sections) >= 1


@pytest.mark.zero_ai
def test_llm_router_queue_and_circuit_breaker(tmp_path: Path) -> None:
    """Verify tolerant JSON parser, budget lock, 150ms queue coalescing & circuit recovery."""
    # Tolerant parser supports raw JSON, fenced JSON & <narration>+<tool_calls_json>
    narr, payload = parse_tolerant_json_envelope(
        "<narration>Timber creaks underfoot.</narration>\n"
        '<tool_calls_json>{"narration": "Ok", "tool_calls": []}</tool_calls_json>'
    )
    assert narr == "Timber creaks underfoot."
    assert payload == {"narration": "Ok", "tool_calls": []}

    # Tier A never invokes transport
    stub = _SequenceTransport(["should_not_be_called"])
    router_a = LlmRouter(LlmProviderConfig(tier="tier_a_none", provider="none"), transport=stub)
    resp_a = router_a.complete(LlmRequest(task_id="t1", prompt_text="hello"))
    assert resp_a.used_zero_ai_short_circuit is True
    assert stub.calls == []

    # Cloud budget enforcement with UsageLedgerStore
    ledger = UsageLedgerStore(tmp_path / "camp_budget", campaign_id="cb")
    budget = BudgetConfig(
        session_cap_usd=0.05,
        confirm_threshold_usd=0.02,
        overrun_policy="pause_and_fallback",
    )
    router_c = LlmRouter(
        LlmProviderConfig(tier="tier_c_cloud", provider="openai", model="gpt-4o-mini"),
        transport=_SequenceTransport([json.dumps({"narration": "Done", "tool_calls": []})]),
        usage_ledger=ledger,
        budget_config=budget,
    )
    blocked = router_c.complete(
        LlmRequest(
            task_id="paid_turn",
            prompt_text="prompt",
            session_id="s1",
            estimated_call_cost_usd=0.10,
        )
    )
    assert blocked.budget_blocked is True

    # Priority + 150ms coalescing + single-flight lock + 1-click deterministic bypass
    queue = LocalLlmQueue(coalesce_window_ms=150)
    j1 = queue.enqueue(
        "room_1", LlmRequest(task_id="gm_turn", prompt_text="first"), logical_ts_ms=10
    )
    j2 = queue.enqueue(
        "room_1", LlmRequest(task_id="gm_turn", prompt_text="second"), logical_ts_ms=80
    )
    assert j1.job_id == j2.job_id
    assert j2.coalesced_count == 2
    j_high = queue.enqueue(
        "room_2", LlmRequest(task_id="urgent", prompt_text="high"), priority=0, logical_ts_ms=200
    )
    acquired = queue.acquire_next()
    assert acquired is not None
    assert acquired.job_id == j_high.job_id
    assert queue.acquire_next() is None  # single-flight lock held
    bypassed = queue.resolve_deterministically_now(j_high.job_id)
    assert bypassed.status == "bypassed_deterministic"
    assert queue.in_flight_job_id is None

    # Circuit breaker opens on consecutive failures, fails over, and closes on recovery
    flaky = _SequenceTransport(
        [
            RuntimeError("timeout 1"),
            RuntimeError("timeout 2"),
            json.dumps({"narration": "Recovered", "tool_calls": []}),
        ]
    )
    fb = AiFallbackRouter(
        LlmRouter(LlmProviderConfig(tier="tier_b_local", provider="ollama"), transport=flaky),
        failure_threshold=2,
        cooldown_ticks=3,
    )
    r1 = fb.generate(LlmRequest(task_id="t1", prompt_text="hi"))
    assert r1.used_deterministic_fallback is True
    assert fb.get_status().state == "closed"

    r2 = fb.generate(LlmRequest(task_id="t2", prompt_text="hi"))
    assert r2.circuit_state == "open"
    assert r2.status_badge == FALLBACK_STATUS_BADGE

    # While open, transport is NOT called until cooldown ticks advance to half_open
    calls_before = len(flaky.calls)
    r3 = fb.generate(LlmRequest(task_id="t3", prompt_text="hi"))
    assert r3.circuit_state == "open"
    assert len(flaky.calls) == calls_before

    fb.advance_tick(3)
    assert fb.get_status().state == "half_open"
    r4 = fb.generate(LlmRequest(task_id="t4", prompt_text="hi"))
    assert r4.used_deterministic_fallback is False
    assert r4.circuit_state == "closed"
