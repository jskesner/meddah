"""Freeform intent skill matcher & 1-click Improvised Stunt resolver (0 LLM calls)."""

from __future__ import annotations

import re

from app.agents.contracts import RollPromptProposal, StuntOutcomeKind, StuntResolutionResult
from app.ruleset_vm.blocks import RulesetSchema
from app.ruleset_vm.module_registry import MeddahModuleManifest, ModuleProvides
from app.ruleset_vm.randomizers import resolve_randomizer
from app.ruleset_vm.rng import DeterministicRngStream
from app.ruleset_vm.vm import (
    EntityState,
    SceneState,
    VmEvent,
    apply_event,
    apply_sheet_override,
    compute_entity_view,
    execute_action,
)

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="improvised_stunt_resolver",
    spec_section="1.3.3",
    label="Freeform Skill Intent Matcher & 1-Click Improvised Stunt Resolver",
    requires_primitives=(),
    provides=ModuleProvides(
        commands=("stunt", "improvise"),
        ui_panels=("ImprovisedStuntCard", "RollPromptCard"),
        schema_blocks=("RollPromptProposal", "StuntResolutionResult"),
    ),
    scope="campaign",
    ai_dependency="none",
)

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")
_INTENT_CLUSTERS: dict[str, tuple[str, ...]] = {
    "athletic": ("leap", "jump", "swing", "climb", "vault", "kick", "shove", "sprint", "balance"),
    "stealth": ("sneak", "hide", "slip", "creep", "shadow", "silent", "skulk", "conceal"),
    "tinker": ("pick", "lock", "disarm", "pry", "rig", "bypass", "sabotage", "jam"),
    "social": ("convince", "persuade", "bluff", "intimidate", "bribe", "distract", "rally"),
    "investigate": (
        "search",
        "inspect",
        "study",
        "decipher",
        "analyze",
        "track",
        "clue",
        "observe",
    ),
    "combat": ("strike", "attack", "slash", "shoot", "parry", "trip", "grapple", "throw"),
}


def _tokenize(text: str) -> set[str]:
    return {tok.lower() for tok in _TOKEN_RE.findall(text)}


def _active_clusters(tokens: set[str]) -> set[str]:
    found: set[str] = set()
    for cluster, words in _INTENT_CLUSTERS.items():
        if tokens & set(words):
            found.add(cluster)
    return found


def match_freeform_intent(
    ruleset: RulesetSchema,
    actor: EntityState,
    raw_text: str,
    *,
    target_entity_id: str | None = None,
    obstacle_dc: int = 12,
    prompt_seq: int = 1,
) -> RollPromptProposal:
    """Map any freeform action string into a structured skill check or Improvised Stunt card."""
    _ = actor
    cleaned = raw_text.strip() or "improvise"
    tokens = _tokenize(cleaned)
    clusters = _active_clusters(tokens)
    cluster_words: set[str] = set()
    for cname in clusters:
        cluster_words.update(_INTENT_CLUSTERS[cname])
    search_tokens = tokens | clusters | cluster_words

    best_action_id: str | None = None
    best_action_score = 0.0
    for aid in sorted(ruleset.actions):
        act = ruleset.actions[aid]
        cand_tokens = _tokenize(aid) | _tokenize(act.label) | {t.lower() for t in act.tags}
        overlap = len(search_tokens & cand_tokens)
        score = float(overlap)
        if aid.lower() in cleaned.lower():
            score += 2.0
        if score > best_action_score:
            best_action_score = score
            best_action_id = aid

    best_res_id: str | None = None
    if best_action_id is not None and ruleset.actions[best_action_id].resolution_id:
        best_res_id = ruleset.actions[best_action_id].resolution_id
    elif ruleset.resolutions:
        best_res_score = -1.0
        for rid in sorted(ruleset.resolutions):
            mech = ruleset.resolutions[rid]
            cand_tokens = _tokenize(rid) | _tokenize(mech.label)
            score = float(len(search_tokens & cand_tokens))
            if score > best_res_score:
                best_res_score = score
                best_res_id = rid

    best_prop_id: str | None = None
    best_prop_score = 0
    for pid in sorted(ruleset.properties):
        prop = ruleset.properties[pid]
        cand_tokens = _tokenize(pid) | _tokenize(prop.label)
        overlap = len(search_tokens & cand_tokens)
        if overlap > best_prop_score:
            best_prop_score = overlap
            best_prop_id = pid
    if best_prop_id is None and ruleset.properties:
        best_prop_id = sorted(ruleset.properties)[0]

    suggested_cond: str | None = None
    for cid in sorted(ruleset.conditions):
        if any(w in cid.lower() for w in ("prone", "stagger", "blind", "distract", "off_balance")):
            suggested_cond = cid
            break
    if suggested_cond is None and ruleset.conditions:
        suggested_cond = sorted(ruleset.conditions)[0]

    is_stunt = best_action_score < 2.0 or len(tokens) >= 4
    confidence = min(1.0, round(0.35 + (best_action_score * 0.2), 2))
    stakes = (
        "Success applies your chosen improvised stunt outcome against the obstacle or foe."
        if is_stunt
        else f"Success resolves '{best_action_id}' against difficulty {obstacle_dc}."
    )
    return RollPromptProposal(
        prompt_id=f"prompt_{prompt_seq:05d}",
        actor_id=actor.entity_id,
        action_summary=cleaned,
        matched_action_id=best_action_id if best_action_score > 0 else None,
        matched_resolution_id=best_res_id,
        matched_property_id=best_prop_id,
        difficulty_target=max(1, obstacle_dc),
        stakes_summary=stakes,
        confidence=confidence,
        is_improvised_stunt=is_stunt,
        suggested_condition_id=suggested_cond,
        target_entity_id=target_entity_id,
    )


def resolve_improvised_stunt(
    ruleset: RulesetSchema,
    state: SceneState,
    prompt: RollPromptProposal,
    *,
    chosen_outcome: StuntOutcomeKind,
    condition_id: str | None = None,
    actor_seat_id: str | None = None,
) -> StuntResolutionResult:
    """Resolve an Improvised Stunt deterministically via Layer-0 VM & audited events."""
    if prompt.actor_id not in state.entities:
        raise KeyError(f"Unknown actor entity '{prompt.actor_id}'")

    cur_state = state
    emitted: list[VmEvent] = []
    roll_total: int | float = 0
    breakdown = ""
    success = True

    used_action = False
    if prompt.matched_action_id and prompt.matched_action_id in ruleset.actions:
        act = ruleset.actions[prompt.matched_action_id]
        target_arg = (
            prompt.target_entity_id
            if prompt.target_entity_id and prompt.target_entity_id in cur_state.entities
            else None
        )
        if not act.requires_target or target_arg is not None:
            try:
                res = execute_action(
                    ruleset,
                    cur_state,
                    prompt.actor_id,
                    prompt.matched_action_id,
                    target_id=target_arg,
                )
                cur_state = res.state
                emitted.extend(res.events)
                used_action = True
                if res.roll_result is not None:
                    roll_total = res.roll_result.total
                    breakdown = res.roll_result.breakdown
                    tid = (res.roll_result.tier_id or "").lower()
                    if any(w in tid for w in ("fail", "miss", "fumble", "glitch")):
                        success = False
            except (PermissionError, ValueError):
                used_action = False

    if not used_action:
        mech = (
            ruleset.resolutions.get(prompt.matched_resolution_id)
            if prompt.matched_resolution_id
            else None
        )
        if mech is None and ruleset.resolutions:
            mech = ruleset.resolutions[sorted(ruleset.resolutions)[0]]

        if mech is not None and mech.randomizer.kind != "none":
            stream_state = cur_state.rng_streams.get("dice")
            rng = DeterministicRngStream(
                seed=stream_state.seed if stream_state else cur_state.scene_id,
                stream_name="dice",
                position=stream_state.position if stream_state else 0,
            )
            actor_view = compute_entity_view(ruleset, cur_state.entities[prompt.actor_id])
            eval_ctx: dict[str, object] = {"@self": actor_view.to_eval_context()}
            roll_res, _ = resolve_randomizer(
                mech.randomizer,
                rng,
                eval_ctx,
                deck_specs=ruleset.decks,
                deck_states=cur_state.decks,
                target_value=prompt.difficulty_target,
                tiers=mech.tiers,
            )
            rng_evt = VmEvent(
                event_id=f"evt_{cur_state.scene_id}_{cur_state.event_seq + 1:06d}",
                event_type="RNG_ADVANCED",
                actor_id=prompt.actor_id,
                payload={"stream_state": rng.snapshot().model_dump(mode="json")},
            )
            emitted.append(rng_evt)
            cur_state = apply_event(ruleset, cur_state, rng_evt)
            roll_total = roll_res.total
            breakdown = roll_res.breakdown
            if roll_res.tier_id is not None:
                tid = roll_res.tier_id.lower()
                success = not any(w in tid for w in ("fail", "miss", "fumble", "glitch"))
            else:
                success = roll_total >= prompt.difficulty_target
        else:
            roll_total = prompt.difficulty_target
            breakdown = "Narrative tag resolution succeeded."
            success = True

    seat = actor_seat_id or prompt.actor_id
    applied_summary = "Stunt attempt failed without secondary effect."
    if success:
        target_id = (
            prompt.target_entity_id
            if prompt.target_entity_id and prompt.target_entity_id in cur_state.entities
            else None
        )
        if chosen_outcome == "inflict_condition":
            if target_id is None:
                cur_state, ov_evt = apply_sheet_override(
                    ruleset,
                    cur_state,
                    entity_id=prompt.actor_id,
                    add_tags=("tactical_advantage",),
                    actor_seat_id=seat,
                    reason=f"stunt:{prompt.prompt_id}:no_target_advantage",
                )
                emitted.append(ov_evt)
                applied_summary = (
                    f"No enemy target specified; granted 'tactical_advantage' to {prompt.actor_id}."
                )
            else:
                chosen_cond = condition_id or prompt.suggested_condition_id
                if chosen_cond and chosen_cond in ruleset.conditions:
                    cur_state, ov_evt = apply_sheet_override(
                        ruleset,
                        cur_state,
                        entity_id=target_id,
                        add_conditions=(chosen_cond,),
                        actor_seat_id=seat,
                        reason=f"stunt:{prompt.prompt_id}:inflict_condition",
                    )
                    emitted.append(ov_evt)
                    applied_summary = f"Inflicted condition '{chosen_cond}' on {target_id}."
                else:
                    cur_state, ov_evt = apply_sheet_override(
                        ruleset,
                        cur_state,
                        entity_id=target_id,
                        add_tags=("off_balance",),
                        actor_seat_id=seat,
                        reason=f"stunt:{prompt.prompt_id}:inflict_tag",
                    )
                    emitted.append(ov_evt)
                    applied_summary = f"Applied improvised 'off_balance' tag to {target_id}."
        elif chosen_outcome == "improvised_damage_push":
            if target_id is None:
                cur_state, ov_evt = apply_sheet_override(
                    ruleset,
                    cur_state,
                    entity_id=prompt.actor_id,
                    add_tags=("tactical_advantage",),
                    actor_seat_id=seat,
                    reason=f"stunt:{prompt.prompt_id}:no_target_advantage",
                )
                emitted.append(ov_evt)
                applied_summary = (
                    f"No enemy target specified; granted 'tactical_advantage' to {prompt.actor_id}."
                )
            else:
                ent = cur_state.entities[target_id]
                pool_overrides: dict[str, int] = {}
                if ent.pools:
                    first_pool = sorted(ent.pools)[0]
                    pool_overrides[first_pool] = max(0, ent.pools[first_pool] - 2)
                cur_state, ov_evt = apply_sheet_override(
                    ruleset,
                    cur_state,
                    entity_id=target_id,
                    pool_overrides=pool_overrides or None,
                    add_tags=("pushed_back",),
                    actor_seat_id=seat,
                    reason=f"stunt:{prompt.prompt_id}:improvised_damage_push",
                )
                emitted.append(ov_evt)
                applied_summary = f"Dealt improvised impact and pushed {target_id}."
        elif chosen_outcome == "create_advantage":
            cur_state, ov_evt = apply_sheet_override(
                ruleset,
                cur_state,
                entity_id=prompt.actor_id,
                add_tags=("stunt_advantage",),
                actor_seat_id=seat,
                reason=f"stunt:{prompt.prompt_id}:create_advantage",
            )
            emitted.append(ov_evt)
            applied_summary = f"Granted situational 'stunt_advantage' to {prompt.actor_id}."
        else:
            cur_state, ov_evt = apply_sheet_override(
                ruleset,
                cur_state,
                entity_id=prompt.actor_id,
                add_tags=("repositioned",),
                actor_seat_id=seat,
                reason=f"stunt:{prompt.prompt_id}:traverse_obstacle",
            )
            emitted.append(ov_evt)
            applied_summary = f"Repositioned {prompt.actor_id} past the obstacle."

    return StuntResolutionResult(
        prompt_id=prompt.prompt_id,
        chosen_outcome=chosen_outcome,
        success=success,
        roll_total=roll_total,
        roll_breakdown=breakdown,
        applied_summary=applied_summary,
        scene_state=cur_state,
        events=tuple(emitted),
    )
