"""AI GM Orchestrator enforcing ADR-0057 AI/VM consistency, retries & deterministic fallback."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.agents.ai_fallback_router import AiFallbackRouter
from app.agents.canonical_deed_ledger import EpisodicMemorySummary
from app.agents.context_budget import (
    ContextBudgetConfig,
    ContextSectionInput,
    assemble_micro_prompt,
)
from app.agents.contracts import DeedFact, RollPromptProposal
from app.agents.deterministic_gm_director import DeterministicGmDirector
from app.agents.gm_difficulty_and_mercy_director import GmDifficultyConfig
from app.agents.improvised_stunt_resolver import match_freeform_intent
from app.agents.llm_router import LlmRequest
from app.agents.prompt_manager import PromptLibrary
from app.ruleset_vm.blocks import RulesetSchema
from app.ruleset_vm.module_registry import MeddahModuleManifest, ModuleProvides
from app.ruleset_vm.vm import SceneState, VmEvent, apply_event, execute_action
from app.world_gen.contracts import ChronologySnapshot, WorldNode

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="ai_gm",
    spec_section="1.3.1",
    label="Context-Efficient AI GM & ADR-0057 Tool-Call Consistency Validator",
    requires_primitives=(),
    provides=ModuleProvides(
        commands=("gm", "narrate"),
        ui_panels=("AiGmStatusBadge", "RollPromptBanner"),
        schema_blocks=("AiToolCall", "AiGmTurnResult", "PlaystyleToneProfile"),
    ),
    scope="campaign",
    ai_dependency="none",
)

AiToolName = Literal["execute_action", "propose_skill_check", "advance_clock", "narrate_only"]


class PlaystyleToneProfile(BaseModel):
    """Configurable tone, pacing & theme directives injected safely into AI GM prompts."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    profile_id: str = "classic_adventure"
    tone_tags: tuple[str, ...] = ("grounded", "evocative")
    rules_rigor: str = "strict_raw"


class AiToolCall(BaseModel):
    """Structured tool call proposed by an AI backend before VM validation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tool_name: AiToolName
    arguments: dict[str, object] = Field(default_factory=dict)


class AiGmProposalEnvelope(BaseModel):
    """Grammar-constrained JSON envelope proposed by Tier B/C GM inference."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    narration: str = ""
    tool_calls: tuple[AiToolCall, ...] = ()
    claimed_entity_ids: tuple[str, ...] = ()
    claimed_condition_ids: tuple[str, ...] = ()


class AiGmTurnResult(BaseModel):
    """Verified, state-consistent outcome of one AI or deterministic GM turn."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    narration: str
    used_deterministic_fallback: bool
    retry_count: int = 0
    rejected_reasons: tuple[str, ...] = ()
    roll_prompts: tuple[RollPromptProposal, ...] = ()
    scene_state: SceneState
    vm_events: tuple[VmEvent, ...] = ()
    prompt_hash: str = ""
    prompt_tokens: int = 0
    status_badge: str = ""


class AiGmOrchestrator:
    """Coordinates bounded micro-prompts, ADR-0057 validation, retries & Tier-A failover."""

    def __init__(
        self,
        fallback_router: AiFallbackRouter,
        deterministic_director: DeterministicGmDirector,
        prompt_library: PromptLibrary | None = None,
        *,
        difficulty_config: GmDifficultyConfig | None = None,
        tone_profile: PlaystyleToneProfile | None = None,
        budget_config: ContextBudgetConfig | None = None,
        max_retries: int = 2,
    ) -> None:
        self._fallback = fallback_router
        self._director = deterministic_director
        self._prompts = prompt_library or PromptLibrary()
        self._difficulty = difficulty_config or GmDifficultyConfig()
        self._tone = tone_profile or PlaystyleToneProfile()
        self._budget_cfg = budget_config or ContextBudgetConfig()
        self._max_retries = max(0, max_retries)

    def validate_proposal(
        self,
        ruleset: RulesetSchema,
        state: SceneState,
        envelope: AiGmProposalEnvelope,
    ) -> list[str]:
        """Verify every proposed tool call & factual claim against ruleset & SceneState."""
        errors: list[str] = []
        for eid in envelope.claimed_entity_ids:
            if eid not in state.entities:
                errors.append(f"State contradiction: entity '{eid}' does not exist in scene.")
        for cid in envelope.claimed_condition_ids:
            if cid not in ruleset.conditions:
                errors.append(f"Rule hallucination: condition '{cid}' missing from ruleset.")

        for idx, call in enumerate(envelope.tool_calls):
            args = call.arguments
            if call.tool_name == "execute_action":
                aid = str(args.get("action_id", ""))
                actor_id = str(args.get("actor_id", ""))
                raw_target = args.get("target_id")
                target_id = str(raw_target) if raw_target is not None else None
                if actor_id not in state.entities:
                    errors.append(f"Tool#{idx}: unknown actor_id '{actor_id}'.")
                    continue
                act = ruleset.actions.get(aid)
                if act is None:
                    errors.append(f"Tool#{idx}: unknown action_id '{aid}'.")
                    continue
                if act.requires_target and (not target_id or target_id not in state.entities):
                    errors.append(f"Tool#{idx}: action '{aid}' requires a valid target_id.")
                elif target_id is not None and target_id not in state.entities:
                    errors.append(f"Tool#{idx}: unknown target_id '{target_id}'.")
            elif call.tool_name == "propose_skill_check":
                actor_id = str(args.get("actor_id", ""))
                action_text = str(args.get("action_text", "")).strip()
                if actor_id not in state.entities:
                    errors.append(f"Tool#{idx}: unknown actor_id '{actor_id}'.")
                if not action_text:
                    errors.append(f"Tool#{idx}: empty action_text.")
            elif call.tool_name == "advance_clock":
                clock_id = str(args.get("clock_id", "")).strip()
                delta = args.get("delta")
                if not clock_id:
                    errors.append(f"Tool#{idx}: empty clock_id.")
                if not isinstance(delta, int) or isinstance(delta, bool):
                    errors.append(f"Tool#{idx}: clock delta must be an integer.")
        return errors

    def _deterministic_fallback_turn(
        self,
        ruleset: RulesetSchema,
        state: SceneState,
        *,
        actor_id: str,
        player_input: str,
        scene_node: WorldNode | None,
        chronology: ChronologySnapshot | None,
        target_id: str | None,
        retries: int,
        rejected_reasons: Sequence[str],
        badge: str,
    ) -> AiGmTurnResult:
        prop_turn = self._director.propose_player_check(
            ruleset,
            state.entities[actor_id],
            player_input,
            target_entity_id=target_id,
        )
        prompts = (prop_turn.roll_proposal,) if prop_turn.roll_proposal is not None else ()
        if scene_node is not None and chronology is not None:
            scene_turn = self._director.narrate_scene(
                scene_node,
                chronology,
                visible_entities=tuple(e.name for e in state.entities.values()),
            )
            narration = f"{scene_turn.narrative_text} {prop_turn.narrative_text}".strip()
        else:
            narration = prop_turn.narrative_text or "Action routed through deterministic engine."
        return AiGmTurnResult(
            narration=narration,
            used_deterministic_fallback=True,
            retry_count=retries,
            rejected_reasons=tuple(rejected_reasons),
            roll_prompts=prompts,
            scene_state=state,
            status_badge=badge,
        )

    def run_gm_turn(
        self,
        ruleset: RulesetSchema,
        state: SceneState,
        *,
        actor_id: str,
        player_input: str,
        context_sections: ContextSectionInput,
        scene_node: WorldNode | None = None,
        chronology: ChronologySnapshot | None = None,
        target_id: str | None = None,
        session_id: str | None = None,
        safety_directive: str = "",
    ) -> AiGmTurnResult:
        """Run one bounded AI GM turn with ADR-0057 validation, retry & deterministic fallback."""
        if actor_id not in state.entities:
            raise KeyError(f"Unknown actor entity '{actor_id}'")

        micro = assemble_micro_prompt(context_sections, self._budget_cfg)
        prompt_with_safety = (
            f"[SAFETY DIRECTIVES]\n{safety_directive.strip()}\n\n{micro.prompt_text}"
            if safety_directive.strip()
            else micro.prompt_text
        )
        schema = AiGmProposalEnvelope.model_json_schema()
        rejected: list[str] = []
        retries_used = 0
        last_badge = ""

        for attempt in range(self._max_retries + 1):
            retry_note = ""
            if rejected:
                retry_note = f" [Previous proposal errors: {'; '.join(rejected)}]"
            rendered = self._prompts.render(
                "tool_proposal",
                {
                    "actor_id": actor_id,
                    "player_input": f"{player_input}{retry_note}",
                    "micro_prompt": prompt_with_safety,
                },
                model_family=self._fallback.router.config.model.split(":", 1)[0],
            )
            req = LlmRequest(
                task_id="gm_turn",
                prompt_text=rendered.rendered_text,
                prompt_id=rendered.prompt_id,
                prompt_version=rendered.version,
                prompt_hash=rendered.prompt_hash,
                json_schema=schema,
                session_id=session_id,
            )
            routed = self._fallback.generate(req)
            if routed.status_badge:
                last_badge = routed.status_badge
            if routed.used_deterministic_fallback or routed.response.parsed_json is None:
                if routed.failure_reason:
                    rejected.append(routed.failure_reason)
                break

            try:
                envelope = AiGmProposalEnvelope.model_validate(routed.response.parsed_json)
            except Exception as exc:
                rejected.append(f"Invalid envelope schema: {exc}")
                retries_used = attempt + 1
                continue

            val_errors = self.validate_proposal(ruleset, state, envelope)
            if val_errors:
                rejected.extend(val_errors)
                retries_used = attempt + 1
                continue

            # All tool calls verified -> execute strictly through Layer-0 VM!
            cur_state = state
            emitted: list[VmEvent] = []
            roll_prompts: list[RollPromptProposal] = []
            for seq_i, call in enumerate(envelope.tool_calls, start=1):
                args = call.arguments
                if call.tool_name == "execute_action":
                    raw_tgt = args.get("target_id")
                    res = execute_action(
                        ruleset,
                        cur_state,
                        str(args["actor_id"]),
                        str(args["action_id"]),
                        target_id=str(raw_tgt) if raw_tgt is not None else None,
                    )
                    cur_state = res.state
                    emitted.extend(res.events)
                elif call.tool_name == "propose_skill_check":
                    act_ent = cur_state.entities[str(args["actor_id"])]
                    raw_tgt = args.get("target_id")
                    dc_raw = args.get("difficulty_target", 12)
                    dc_val = (
                        int(dc_raw)
                        if isinstance(dc_raw, int) and not isinstance(dc_raw, bool)
                        else 12
                    )
                    roll_prompts.append(
                        match_freeform_intent(
                            ruleset,
                            act_ent,
                            str(args["action_text"]),
                            target_entity_id=str(raw_tgt) if raw_tgt is not None else None,
                            obstacle_dc=dc_val,
                            prompt_seq=seq_i,
                        )
                    )
                elif call.tool_name == "advance_clock":
                    cid = str(args["clock_id"])
                    delta = int(args["delta"])  # type: ignore[arg-type]
                    next_val = max(0, cur_state.clocks.get(cid, 0) + delta)
                    evt = VmEvent(
                        event_id=f"evt_{cur_state.scene_id}_{cur_state.event_seq + 1:06d}",
                        event_type="CLOCK_ADVANCED",
                        actor_id=actor_id,
                        payload={"clock_id": cid, "new_value": next_val},
                    )
                    emitted.append(evt)
                    cur_state = apply_event(ruleset, cur_state, evt)

            return AiGmTurnResult(
                narration=envelope.narration or routed.response.narration_text,
                used_deterministic_fallback=False,
                retry_count=attempt,
                rejected_reasons=tuple(rejected),
                roll_prompts=tuple(roll_prompts),
                scene_state=cur_state,
                vm_events=tuple(emitted),
                prompt_hash=rendered.prompt_hash,
                prompt_tokens=micro.total_tokens,
            )

        return self._deterministic_fallback_turn(
            ruleset,
            state,
            actor_id=actor_id,
            player_input=player_input,
            scene_node=scene_node,
            chronology=chronology,
            target_id=target_id,
            retries=retries_used,
            rejected_reasons=rejected,
            badge=last_badge,
        )


def compile_session_recap(
    deeds: Sequence[DeedFact],
    summaries: Sequence[EpisodicMemorySummary],
    *,
    active_quest_titles: Sequence[str] = (),
    episode_title: str = "Previously On...",
) -> str:
    """Compile a deterministic Zero-AI episode recap & highlight digest from deeds."""
    lines = [f"# {episode_title}", ""]
    if summaries:
        lines.append("## Episode Summary")
        for summ in summaries[:4]:
            lines.append(f"- {summ.text}")
        lines.append("")
    if deeds:
        lines.append("## Key Canonical Deeds")
        for deed in deeds[:8]:
            lines.append(f"- {deed.summary}")
        lines.append("")
    if active_quest_titles:
        lines.append("## Active Threads")
        for title in active_quest_titles:
            lines.append(f"- {title}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"
