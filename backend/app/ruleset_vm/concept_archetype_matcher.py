"""Deterministic Session-Zero Concept Keyword Matcher for Zero-AI Creation (§1.1.4.C.2)."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from pydantic import BaseModel, ConfigDict, Field

from app.ruleset_vm.advancement import (
    CreationGraphSpec,
    PackageOptionSpec,
    PackagePickStepSpec,
    PointBuyStepSpec,
    RandomRollStepSpec,
    StandardArrayStepSpec,
    apply_package_pick,
    apply_point_buy,
    apply_standard_array,
    assign_rolled_attributes,
    finalize_character,
    muster_out_lifepath,
    roll_random_attributes,
    start_creation_session,
    step_lifepath_term,
)
from app.ruleset_vm.ast_evaluator import ScalarValue, evaluate_formula
from app.ruleset_vm.blocks import RulesetSchema
from app.ruleset_vm.rng import SceneRngRegistry
from app.ruleset_vm.vm import EntityState, compute_entity_view

_TOKEN_RE = re.compile(r"[a-z0-9_]+")


def _tokenize_terms(text: str) -> set[str]:
    return {tok for tok in _TOKEN_RE.findall(text.lower()) if len(tok) >= 2}


def _empty_str_str_dict() -> dict[str, str]:
    return {}


def _empty_str_scalar_dict() -> dict[str, ScalarValue]:
    return {}


class ConceptStepSelection(BaseModel):
    """Summary of one deterministically chosen creation graph step."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    step_id: str
    kind: str
    chosen_id: str
    score: float


class ConceptDraftResult(BaseModel):
    """Rules-legal Session-Zero character draft synthesized deterministically from concept text."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    concept_text: str
    matched_packages: dict[str, str] = Field(default_factory=_empty_str_str_dict)
    allocated_properties: dict[str, ScalarValue] = Field(default_factory=_empty_str_scalar_dict)
    matched_compendium_ids: tuple[str, ...] = ()
    step_selections: tuple[ConceptStepSelection, ...] = ()
    rationale: tuple[str, ...] = ()
    entity: EntityState


def _score_package_option(
    option: PackageOptionSpec,
    concept_tokens: set[str],
    compendium_tokens: set[str],
) -> tuple[float, tuple[str, ...]]:
    opt_text = " ".join(
        [
            option.option_id.replace("_", " "),
            option.label,
            *option.granted_tags,
            *option.granted_actions,
            *option.property_bonuses.keys(),
        ]
    )
    opt_tokens = _tokenize_terms(opt_text)
    direct_hits = sorted(concept_tokens & opt_tokens)
    comp_hits = sorted(compendium_tokens & opt_tokens)
    score = float(len(direct_hits) * 3 + len(comp_hits))
    reasons: list[str] = []
    if direct_hits:
        reasons.append(f"{option.label}: matched concept terms {', '.join(direct_hits)}")
    elif comp_hits:
        reasons.append(f"{option.label}: matched compendium terms {', '.join(comp_hits)}")
    return score, tuple(reasons)


def _solve_point_buy_allocations(
    step: PointBuyStepSpec,
    ranked_props: Sequence[str],
) -> dict[str, int]:
    """Allocate point-buy budget greedily along property priority while staying legal."""
    allocations: dict[str, int] = dict.fromkeys(step.target_properties, step.min_score)

    def _cost_for(score: int) -> int:
        if step.cost_table:
            return step.cost_table.get(score, score - step.base_value)
        return score - step.base_value

    spent = sum(_cost_for(v) for v in allocations.values())
    if spent > step.budget_points and step.min_score > step.base_value:
        allocations = dict.fromkeys(step.target_properties, step.base_value)
        spent = sum(_cost_for(v) for v in allocations.values())

    changed = True
    while changed:
        changed = False
        for prop_id in ranked_props:
            cur = allocations[prop_id]
            nxt = cur + 1
            if nxt > step.max_score:
                continue
            if step.cost_table and nxt not in step.cost_table:
                continue
            delta = _cost_for(nxt) - _cost_for(cur)
            if delta <= 0 or spent + delta <= step.budget_points:
                allocations[prop_id] = nxt
                spent += delta
                changed = True
    return allocations


def match_concept_to_creation_draft(
    ruleset: RulesetSchema,
    creation_graph: CreationGraphSpec,
    concept_text: str,
    *,
    character_name: str = "Traveler",
    entity_id: str = "pc_lead",
    compendium_entries: Sequence[Mapping[str, object]] = (),
    seed: str = "concept-draft",
) -> ConceptDraftResult:
    """Match a plain-English character concept deterministically onto a rules-legal draft."""
    concept_tokens = _tokenize_terms(concept_text)

    matched_comp_ids: list[str] = []
    compendium_tokens: set[str] = set()
    scored_comp: list[tuple[int, str, set[str]]] = []
    for idx, entry in enumerate(compendium_entries):
        title = str(entry.get("title") or "")
        body = str(entry.get("body") or "")
        category = str(entry.get("category") or "")
        entry_id = str(entry.get("entry_id") or f"entry_{idx}")
        entry_tokens = _tokenize_terms(f"{title} {category} {body}")
        overlap = len(concept_tokens & entry_tokens)
        if overlap > 0:
            scored_comp.append((overlap, entry_id, entry_tokens))
    scored_comp.sort(key=lambda item: (-item[0], item[1]))
    for _overlap, entry_id, entry_tokens in scored_comp[:5]:
        matched_comp_ids.append(entry_id)
        compendium_tokens.update(entry_tokens)

    session = start_creation_session(
        creation_graph,
        ruleset,
        entity_id=entity_id,
        name=character_name.strip() or "Traveler",
    )
    rng_registry = SceneRngRegistry(scene_seed=seed or "concept-draft")

    # Track property affinities as packages are selected so downstream stat steps prioritize them.
    prop_weights: dict[str, float] = {}
    for pid, prop in ruleset.properties.items():
        p_tokens = _tokenize_terms(f"{pid.replace('_', ' ')} {prop.label} {prop.category}")
        prop_weights[pid] = float(
            len(concept_tokens & p_tokens) * 3 + len(compendium_tokens & p_tokens)
        )

    matched_packages: dict[str, str] = {}
    step_selections: list[ConceptStepSelection] = []
    rationale: list[str] = []

    def _ranked_props(target_props: tuple[str, ...]) -> list[str]:
        return sorted(target_props, key=lambda p: (-prop_weights.get(p, 0.0), p))

    # First pass for non-stat or pre-ordered steps, running in exact graph step order
    for step in creation_graph.steps:
        if isinstance(step, PackagePickStepSpec):
            cur_entity = EntityState(
                entity_id=session.entity_id,
                name=session.name,
                base_properties=dict(session.base_properties),
                pools=dict(session.pools),
                tags=session.tags,
                granted_actions=session.granted_actions,
                is_player_controlled=True,
            )
            cur_view = compute_entity_view(ruleset, cur_entity)
            eval_ctx: dict[str, object] = {"@self": cur_view.to_eval_context()}
            eligible_options = [
                opt for opt in step.options if bool(evaluate_formula(opt.requires, eval_ctx))
            ]
            pool = eligible_options or list(step.options)
            best_opt = pool[0]
            best_score = -1.0
            best_reasons: tuple[str, ...] = ()
            for opt in pool:
                sc, reasons = _score_package_option(opt, concept_tokens, compendium_tokens)
                if sc > best_score:
                    best_score = sc
                    best_opt = opt
                    best_reasons = reasons

            sub_picks: dict[str, list[str]] = {}
            for sub in best_opt.sub_choices:
                ranked_subs = sorted(
                    sub.options,
                    key=lambda o: (
                        -len(
                            concept_tokens
                            & _tokenize_terms(f"{o.option_id} {o.label} {' '.join(o.granted_tags)}")
                        ),
                        o.option_id,
                    ),
                )
                sub_picks[sub.choice_id] = [o.option_id for o in ranked_subs[: sub.pick_count]]

            session = apply_package_pick(
                ruleset,
                session,
                step,
                best_opt.option_id,
                sub_selections=sub_picks,
            )
            matched_packages[step.step_id] = best_opt.option_id
            for bonus_prop, bonus_val in best_opt.property_bonuses.items():
                prop_weights[bonus_prop] = (
                    prop_weights.get(bonus_prop, 0.0) + abs(float(bonus_val)) + 1.5
                )
            step_selections.append(
                ConceptStepSelection(
                    step_id=step.step_id,
                    kind=step.kind,
                    chosen_id=best_opt.option_id,
                    score=max(0.0, best_score),
                )
            )
            if best_reasons:
                rationale.extend(best_reasons)
            else:
                rationale.append(f"{step.label}: defaulted to {best_opt.label}")

        elif isinstance(step, PointBuyStepSpec):
            ranked = _ranked_props(step.target_properties)
            allocs = _solve_point_buy_allocations(step, ranked)
            session = apply_point_buy(session, step, allocs)
            step_selections.append(
                ConceptStepSelection(
                    step_id=step.step_id,
                    kind=step.kind,
                    chosen_id=",".join(f"{k}={allocs[k]}" for k in ranked[:3]),
                    score=1.0,
                )
            )

        elif isinstance(step, StandardArrayStepSpec):
            ranked = _ranked_props(step.target_properties)
            desc_vals = sorted(step.array_values, reverse=True)
            assignments = dict(zip(ranked, desc_vals, strict=True))
            session = apply_standard_array(session, step, assignments)
            step_selections.append(
                ConceptStepSelection(
                    step_id=step.step_id,
                    kind=step.kind,
                    chosen_id=",".join(f"{k}={assignments[k]}" for k in ranked[:3]),
                    score=1.0,
                )
            )

        elif isinstance(step, RandomRollStepSpec):
            session, rolled = roll_random_attributes(session, step, rng_registry)
            if step.assign_mode == "pool_assign":
                ranked = _ranked_props(step.target_properties)
                desc_vals = sorted(rolled, reverse=True)
                assignments = dict(zip(ranked, desc_vals, strict=True))
                session = assign_rolled_attributes(session, step, assignments)
            step_selections.append(
                ConceptStepSelection(
                    step_id=step.step_id,
                    kind=step.kind,
                    chosen_id=step.assign_mode,
                    score=1.0,
                )
            )

        else:
            cur_entity = EntityState(
                entity_id=session.entity_id,
                name=session.name,
                base_properties=dict(session.base_properties),
                pools=dict(session.pools),
                tags=session.tags,
                granted_actions=session.granted_actions,
                is_player_controlled=True,
            )
            cur_view = compute_entity_view(ruleset, cur_entity)
            eval_ctx = {"@self": cur_view.to_eval_context()}
            eligible_careers = [
                c for c in step.careers if bool(evaluate_formula(c.requires, eval_ctx))
            ] or list(step.careers)
            best_career = max(
                eligible_careers,
                key=lambda c: len(
                    concept_tokens
                    & _tokenize_terms(f"{c.career_id} {c.label} {' '.join(c.mustering_tags)}")
                ),
            )
            session, _ = step_lifepath_term(
                ruleset,
                session,
                step,
                best_career.career_id,
                rng_registry,
            )
            currency_pool = next(iter(sorted(ruleset.resource_pools)), "currency")
            session = muster_out_lifepath(
                session,
                step,
                best_career.career_id,
                currency_pool_id=currency_pool,
            )
            matched_packages[step.step_id] = best_career.career_id
            step_selections.append(
                ConceptStepSelection(
                    step_id=step.step_id,
                    kind=step.kind,
                    chosen_id=best_career.career_id,
                    score=1.0,
                )
            )

    final_entity, _ = finalize_character(creation_graph, ruleset, session)
    return ConceptDraftResult(
        concept_text=concept_text,
        matched_packages=matched_packages,
        allocated_properties=dict(final_entity.base_properties),
        matched_compendium_ids=tuple(matched_comp_ids),
        step_selections=tuple(step_selections),
        rationale=tuple(rationale),
        entity=final_entity,
    )
