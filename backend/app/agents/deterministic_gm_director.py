"""Built-In Solo RPG Oracle, Tactical Utility Evaluator & 5-Domain Deterministic GM Director."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from app.agents.contracts import (
    CoGmAutomationMode,
    CoGmDomain,
    DirectorTurnResponse,
    MeaningRollResult,
    OracleFateResult,
    OracleFateVerdict,
    OracleOdds,
    TacticalActionScore,
)
from app.agents.deterministic_dialogue_broker import DeterministicDialogueBroker
from app.agents.improvised_stunt_resolver import match_freeform_intent
from app.ingestion.compendium_index import CompendiumIndex
from app.ruleset_vm.ast_evaluator import evaluate_formula
from app.ruleset_vm.blocks import RulesetSchema
from app.ruleset_vm.module_registry import MeddahModuleManifest, ModuleProvides
from app.ruleset_vm.rng import DeterministicRngStream
from app.ruleset_vm.vm import EntityState, SceneState, compute_entity_view
from app.world_gen.chronology import assemble_room_description
from app.world_gen.contracts import (
    CampaignWorldOverlay,
    ChronologySnapshot,
    WorldNode,
    WorldTemplate,
)
from app.world_gen.procedural_jit_expander import expand_stub_node

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="deterministic_gm_director",
    spec_section="1.3.1",
    label="Zero-AI Deterministic GM Director, Tactical Scorer & Solo RPG Oracle",
    requires_primitives=(),
    provides=ModuleProvides(
        commands=("oracle", "fate", "meaning", "gm_fallback"),
        ui_panels=("SoloOracleDrawer", "CoGmMatrixPanel"),
        schema_blocks=("OracleFateResult", "MeaningRollResult", "DirectorTurnResponse"),
    ),
    scope="campaign",
    ai_dependency="none",
)

_ODDS_BASE_YES: dict[OracleOdds, int] = {
    "impossible": 10,
    "unlikely": 30,
    "fifty_fifty": 50,
    "likely": 65,
    "very_likely": 80,
    "near_certain": 92,
}
_ORACLE_ACTIONS: tuple[str, ...] = (
    "Reveal",
    "Conceal",
    "Pursued",
    "Fracture",
    "Forsake",
    "Bargain",
    "Guard",
    "Summon",
    "Transform",
    "Expose",
    "Shatter",
    "Deliver",
)
_ORACLE_THEMES: tuple[str, ...] = (
    "Allegiance",
    "Betrayal",
    "Lantern",
    "Horizon",
    "Debt",
    "Memory",
    "Border",
    "Sanctuary",
    "Passage",
    "Signal",
    "Oath",
    "Tide",
)
_ORACLE_DESCRIPTORS: tuple[str, ...] = (
    "rusted",
    "whispering",
    "fractured",
    "ancient",
    "hollow",
    "burning",
    "veiled",
    "frozen",
    "urgent",
    "forgotten",
    "shifting",
    "unseen",
)
_ORACLE_TWISTS: tuple[str, ...] = (
    "An unexpected witness emerges from cover.",
    "The sealed route opens toward a stranger threat.",
    "A trusted informant holds an unspoken bargain.",
    "Environmental hazards shift mid-scene.",
    "A rival crew arrives pursuing the same objective.",
    "What looked abandoned is still actively guarded.",
)
_COMPLICATION_FOCUSES: tuple[str, ...] = (
    "NPC Action",
    "Remote Event",
    "PC Negative",
    "Ambiguous Event",
    "Plot Thread",
    "Move Toward Threat",
)


def roll_meaning_table(
    rng: DeterministicRngStream,
    *,
    custom_actions: Sequence[str] = (),
    custom_themes: Sequence[str] = (),
    custom_descriptors: Sequence[str] = (),
    custom_twists: Sequence[str] = (),
) -> MeaningRollResult:
    """Draw a 4-axis solo inspiration prompt using built-in or customized oracle tables."""
    actions = custom_actions or _ORACLE_ACTIONS
    themes = custom_themes or _ORACLE_THEMES
    descriptors = custom_descriptors or _ORACLE_DESCRIPTORS
    twists = custom_twists or _ORACLE_TWISTS
    return MeaningRollResult(
        action=rng.choice(actions),
        theme=rng.choice(themes),
        descriptor=rng.choice(descriptors),
        twist=rng.choice(twists),
    )


def roll_fate_oracle(
    question: str,
    *,
    odds: OracleOdds = "fifty_fifty",
    chaos_factor: int = 5,
    rng: DeterministicRngStream,
) -> OracleFateResult:
    """Evaluate a Mythic-style Solo Oracle Yes/No query with chaos weighting & twists."""
    eff_chaos = max(1, min(9, chaos_factor))
    base = _ODDS_BASE_YES[odds]
    chaos_shift = (eff_chaos - 5) * 5
    threshold = max(5, min(95, base + chaos_shift))
    roll = rng.randint(1, 100)

    exceptional_yes_cutoff = max(1, threshold // 5)
    exceptional_no_cutoff = min(100, 100 - max(1, (100 - threshold) // 5) + 1)

    verdict: OracleFateVerdict
    if roll <= exceptional_yes_cutoff:
        verdict = "exceptional_yes"
    elif roll <= threshold:
        verdict = "yes"
    elif roll >= exceptional_no_cutoff:
        verdict = "exceptional_no"
    else:
        verdict = "no"

    complication = (roll % 11 == 0) and ((roll // 11) <= eff_chaos)
    focus: str | None = None
    meaning_act: str | None = None
    meaning_theme: str | None = None
    if complication:
        focus = rng.choice(_COMPLICATION_FOCUSES)
        meaning = roll_meaning_table(rng)
        meaning_act = meaning.action
        meaning_theme = meaning.theme

    return OracleFateResult(
        question=question.strip() or "Does the scene shift?",
        odds=odds,
        chaos_factor=eff_chaos,
        threshold_yes=threshold,
        roll_d100=roll,
        verdict=verdict,
        complication_triggered=complication,
        complication_focus=focus,
        meaning_action=meaning_act,
        meaning_theme=meaning_theme,
    )


def score_tactical_actions(
    ruleset: RulesetSchema,
    state: SceneState,
    actor_id: str,
) -> tuple[TacticalActionScore, ...]:
    """Score legal ruleset actions deterministically in <1ms without AI."""
    actor = state.entities.get(actor_id)
    if actor is None:
        raise KeyError(f"Unknown actor entity '{actor_id}'")

    actor_view = compute_entity_view(ruleset, actor)
    actor_ctx = actor_view.to_eval_context()
    target_ctx_cache: dict[str, dict[str, object]] = {}
    enemies = [
        e
        for eid, e in sorted(state.entities.items())
        if eid != actor_id and e.is_player_controlled != actor.is_player_controlled
    ]
    allies = [
        e
        for eid, e in sorted(state.entities.items())
        if e.is_player_controlled == actor.is_player_controlled
    ]

    scores: list[TacticalActionScore] = []
    for aid in sorted(ruleset.actions):
        act = ruleset.actions[aid]
        if set(act.tags) & set(actor_view.blocked_tags):
            continue

        # Verify pool cost affordability
        affordable = True
        for pool_id, cost_formula in act.pool_costs.items():
            raw_cost = evaluate_formula(cost_formula, {"@self": actor_ctx})
            cost_val = (
                int(raw_cost)
                if isinstance(raw_cost, (int, float)) and not isinstance(raw_cost, bool)
                else 0
            )
            if actor.pools.get(pool_id, 0) < cost_val:
                affordable = False
                break
        if not affordable:
            continue

        cand_targets: list[str | None] = (
            [e.entity_id for e in (*enemies, *allies)] if act.requires_target else [None]
        )
        if act.requires_target and not cand_targets:
            continue

        for tid in cand_targets:
            if act.requires_target and tid == actor_id and "self" not in act.tags:
                continue
            target_ent = state.entities.get(tid) if tid else None
            if target_ent is not None and tid is not None:
                target_ctx = target_ctx_cache.get(tid)
                if target_ctx is None:
                    target_ctx = compute_entity_view(ruleset, target_ent).to_eval_context()
                    target_ctx_cache[tid] = target_ctx
            else:
                target_ctx = None
            if act.requires == "true":
                req_ok = True
            else:
                eval_ctx: dict[str, object] = {
                    "@self": actor_ctx,
                    "@target": target_ctx,
                }
                try:
                    req_ok = bool(evaluate_formula(act.requires, eval_ctx))
                except Exception:
                    req_ok = False
            if not req_ok:
                continue

            base_score = 10.0
            rationale_parts = ["legal action"]
            is_foe = target_ent is not None and (
                target_ent.is_player_controlled != actor.is_player_controlled
            )
            has_offensive_tag = bool(
                set(act.tags) & {"attack", "damage", "melee", "ranged", "spell", "offensive"}
            )
            has_support_tag = bool(
                set(act.tags) & {"heal", "restore", "support", "defense", "ward"}
            )

            if is_foe and (has_offensive_tag or act.resolution_id is not None):
                base_score += 25.0
                rationale_parts.append("targets opposing combatant")
            elif target_ent is not None and not is_foe and has_support_tag:
                base_score += 20.0
                rationale_parts.append("supports ally")
            elif tid is None and act.category == "stance":
                base_score += 12.0
                rationale_parts.append("activates beneficial stance")
            elif is_foe and has_support_tag:
                base_score -= 15.0

            scores.append(
                TacticalActionScore(
                    action_id=aid,
                    label=act.label,
                    target_id=tid,
                    score=round(base_score, 2),
                    rationale=", ".join(rationale_parts),
                )
            )

    scores.sort(key=lambda item: (-item.score, item.action_id, item.target_id or ""))
    return tuple(scores)


class DeterministicGmDirector:
    """5-domain Zero-AI GM Director coordinating template narration, dialogue, stunts & oracle."""

    def __init__(
        self,
        *,
        domain_modes: Mapping[CoGmDomain, CoGmAutomationMode] | None = None,
    ) -> None:
        self._modes: dict[CoGmDomain, CoGmAutomationMode] = {
            "scene_description": "auto_execute",
            "npc_dialogue": "auto_execute",
            "combat_tactics": "auto_execute",
            "rules_oracle": "auto_execute",
            "world_generation": "auto_execute",
        }
        if domain_modes:
            for dom, mode in domain_modes.items():
                self._modes[dom] = mode

    def get_domain_mode(self, domain: CoGmDomain) -> CoGmAutomationMode:
        """Return configured automation mode (off / suggest_whisper / auto_execute)."""
        return self._modes[domain]

    def set_domain_mode(self, domain: CoGmDomain, mode: CoGmAutomationMode) -> None:
        """Update automation mode for a single Co-GM Matrix domain."""
        self._modes[domain] = mode

    def narrate_scene(
        self,
        node: WorldNode,
        snapshot: ChronologySnapshot,
        *,
        visible_entities: Sequence[str] = (),
    ) -> DirectorTurnResponse:
        """Domain 1: Assemble 0ms sensory room narration honoring exposure & chronology."""
        mode = self._modes["scene_description"]
        if mode == "off":
            return DirectorTurnResponse(domain="scene_description", mode=mode, executed=False)
        prose = assemble_room_description(node, snapshot)
        if visible_entities:
            prose = f"{prose} Present: {', '.join(visible_entities)}."
        return DirectorTurnResponse(
            domain="scene_description",
            mode=mode,
            executed=(mode == "auto_execute"),
            narrative_text=prose,
        )

    def handle_dialogue(
        self,
        broker: DeterministicDialogueBroker,
        npc_id: str,
        question: str,
        *,
        discovered_clues: Sequence[str] = (),
        held_items: Sequence[str] = (),
        deed_tags: Sequence[str] = (),
    ) -> DirectorTurnResponse:
        """Domain 2: Resolve player speech deterministically via FTS5 Dialogue Broker."""
        mode = self._modes["npc_dialogue"]
        if mode == "off":
            return DirectorTurnResponse(domain="npc_dialogue", mode=mode, executed=False)
        reply = broker.ask_freeform(
            npc_id,
            question,
            discovered_clues=discovered_clues,
            held_items=held_items,
            deed_tags=deed_tags,
        )
        return DirectorTurnResponse(
            domain="npc_dialogue",
            mode=mode,
            executed=(mode == "auto_execute"),
            narrative_text=f"{reply.npc_name}: {reply.reply_text}",
            dialogue_reply=reply,
        )

    def recommend_tactical_turn(
        self,
        ruleset: RulesetSchema,
        state: SceneState,
        actor_id: str,
    ) -> DirectorTurnResponse:
        """Domain 3: Score legal tactical actions and generate template combat narration."""
        mode = self._modes["combat_tactics"]
        if mode == "off":
            return DirectorTurnResponse(domain="combat_tactics", mode=mode, executed=False)
        recs = score_tactical_actions(ruleset, state, actor_id)
        actor_name = state.entities[actor_id].name
        if recs:
            top = recs[0]
            tgt_text = f" against {top.target_id}" if top.target_id else ""
            narration = f"{actor_name} prepares {top.label}{tgt_text}."
        else:
            narration = f"{actor_name} holds position and watches the room."
        return DirectorTurnResponse(
            domain="combat_tactics",
            mode=mode,
            executed=(mode == "auto_execute"),
            narrative_text=narration,
            tactical_recommendations=recs,
        )

    def query_rules_oracle(
        self,
        compendium: CompendiumIndex,
        query: str,
        *,
        limit: int = 3,
    ) -> DirectorTurnResponse:
        """Domain 4: Lookup exact ruleset & compendium citations via SQLite FTS5 BM25."""
        mode = self._modes["rules_oracle"]
        if mode == "off":
            return DirectorTurnResponse(domain="rules_oracle", mode=mode, executed=False)
        hits = compendium.search(query, limit=limit)
        citations_list: list[str] = []
        for h in hits:
            page_part = (
                f" p.{h.entry.citation.page_number}"
                if h.entry.citation.page_number is not None
                else ""
            )
            src = f"{h.entry.citation.source_name}{page_part}"
            citations_list.append(f"[{h.entry.title}] ({src}): {h.snippet}")
        citations = tuple(citations_list)
        text = "\n".join(citations) if citations else f"No compendium citation found for '{query}'."
        return DirectorTurnResponse(
            domain="rules_oracle",
            mode=mode,
            executed=(mode == "auto_execute"),
            narrative_text=text,
            citations=citations,
        )

    def expand_world_stub(
        self,
        world: WorldTemplate,
        overlay: CampaignWorldOverlay,
        node_id: str,
        *,
        seed: str,
    ) -> tuple[DirectorTurnResponse, CampaignWorldOverlay]:
        """Domain 5: Expand unexplored stubs in <5ms into CampaignWorldOverlay."""
        mode = self._modes["world_generation"]
        if mode == "off":
            return DirectorTurnResponse(
                domain="world_generation", mode=mode, executed=False
            ), overlay
        res = expand_stub_node(world, overlay, node_id, seed=seed)
        out_overlay = res.overlay if mode == "auto_execute" else overlay
        return (
            DirectorTurnResponse(
                domain="world_generation",
                mode=mode,
                executed=(mode == "auto_execute"),
                narrative_text=res.expanded_node.description,
                expanded_node_id=res.expanded_node.node_id,
            ),
            out_overlay,
        )

    def propose_player_check(
        self,
        ruleset: RulesetSchema,
        actor: EntityState,
        raw_text: str,
        *,
        target_entity_id: str | None = None,
        obstacle_dc: int = 12,
        prompt_seq: int = 1,
    ) -> DirectorTurnResponse:
        """Convert freeform player action into a clickable skill/stunt roll proposal."""
        proposal = match_freeform_intent(
            ruleset,
            actor,
            raw_text,
            target_entity_id=target_entity_id,
            obstacle_dc=obstacle_dc,
            prompt_seq=prompt_seq,
        )
        return DirectorTurnResponse(
            domain="scene_description",
            mode=self._modes["scene_description"],
            executed=True,
            narrative_text=proposal.stakes_summary,
            roll_proposal=proposal,
        )
