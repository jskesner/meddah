"""RAW-default GM Difficulty Scaling, Screen Roll Fudging, Hints & Anti-TPK Director (ADR-0046)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ruleset_vm.module_registry import MeddahModuleManifest, ModuleProvides

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="gm_mercy",
    spec_section="1.3.4",
    label="RAW-Default GM Difficulty Scaling, Hints & Anti-TPK Mercy Director",
    requires_primitives=(),
    provides=ModuleProvides(
        commands=("hint", "gm_preset"),
        ui_panels=("GmDifficultyPresetDrawer",),
        schema_blocks=("GmDifficultyConfig",),
    ),
    scope="campaign",
    ai_dependency="none",
)

GmStylePresetId = Literal[
    "rules_as_written",
    "balanced_tabletop",
    "story_first_merciful",
    "tactical_challenge",
]
EncounterScalingMode = Literal["static_raw", "bounded_regional_band", "party_balanced_budget"]
RollFudgingPolicy = Literal["open_raw", "hidden_honest", "merciful_gm_screen"]
HintPolicy = Literal["raw_checks_only", "diegetic_nudges", "progressive_on_demand"]
EnemyRuthlessness = Literal[
    "archetype_authentic_raw",
    "wargame_ruthless",
    "tabletop_cinematic",
    "pulp_forgiving",
]
AntiTpkPolicy = Literal[
    "raw_no_intervention",
    "fail_forward_capture",
    "villain_objective_exit",
    "diegetic_miracle_debt",
]


class GmDifficultyConfig(BaseModel):
    """Granular 5-lever GM referee policy defaulting strictly to Rules as Written (RAW)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    preset_id: GmStylePresetId = "rules_as_written"
    encounter_scaling: EncounterScalingMode = "static_raw"
    roll_fudging_policy: RollFudgingPolicy = "open_raw"
    fudge_rolls: bool = False
    allow_boss_fudging: bool = False
    hint_policy: HintPolicy = "raw_checks_only"
    lethality_warning_margin: int = Field(default=3, ge=1)
    stall_turn_threshold: int = Field(default=3, ge=1)
    enemy_ruthlessness: EnemyRuthlessness = "archetype_authentic_raw"
    anti_tpk_policy: AntiTpkPolicy = "raw_no_intervention"
    anti_tpk_override: bool = False


class EncounterScalingDecision(BaseModel):
    """Adjusted encounter tier & wave policy honoring active EncounterScalingMode."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    effective_threat_tier: int
    minion_multiplier: float
    suppress_reserve_wave: bool
    apply_worn_condition: bool
    note: str


class BehindScreenRollDecision(BaseModel):
    """Deterministic roll transparency, crit dampening, cold-streak & survival evaluation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    reveal_roll_breakdown: bool
    fudged: bool
    downgrade_crit: bool
    nudge_luck_delta: int
    clamp_to_min_survivable: bool
    reason: str = ""


class HintAndWarningDecision(BaseModel):
    """Blunder lethality pause prompt & deterministic 3-stage hint output."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    trigger_are_you_sure_warning: bool
    warning_message: str = ""
    hint_stage_revealed: int = 0
    hint_text: str = ""


class EnemyTargetingDecision(BaseModel):
    """Priority order of candidate targets under configured tactical doctrine."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    doctrine: EnemyRuthlessness
    ordered_target_ids: tuple[str, ...]
    confirm_downed_targets: bool


class AntiTpkDecision(BaseModel):
    """Resolution pivot (or RAW refusal) when party reaches critical incapacitation ratio."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    intervened: bool
    policy: AntiTpkPolicy
    pivot_outcome: Literal[
        "raw_resolve",
        "surrender_or_capture",
        "villain_exit_with_objective",
        "patron_or_cavalry_debt",
    ]
    narrative_cost: str = ""


def build_gm_preset_config(preset_id: GmStylePresetId) -> GmDifficultyConfig:
    """Return full GmDifficultyConfig for one of the 4 one-click GM style presets."""
    if preset_id == "rules_as_written":
        return GmDifficultyConfig()
    if preset_id == "balanced_tabletop":
        return GmDifficultyConfig(
            preset_id="balanced_tabletop",
            encounter_scaling="bounded_regional_band",
            roll_fudging_policy="hidden_honest",
            fudge_rolls=False,
            hint_policy="progressive_on_demand",
            enemy_ruthlessness="tabletop_cinematic",
            anti_tpk_policy="fail_forward_capture",
            anti_tpk_override=True,
        )
    if preset_id == "story_first_merciful":
        return GmDifficultyConfig(
            preset_id="story_first_merciful",
            encounter_scaling="party_balanced_budget",
            roll_fudging_policy="merciful_gm_screen",
            fudge_rolls=True,
            allow_boss_fudging=False,
            hint_policy="diegetic_nudges",
            enemy_ruthlessness="pulp_forgiving",
            anti_tpk_policy="fail_forward_capture",
            anti_tpk_override=True,
        )
    return GmDifficultyConfig(
        preset_id="tactical_challenge",
        encounter_scaling="static_raw",
        roll_fudging_policy="open_raw",
        fudge_rolls=False,
        hint_policy="raw_checks_only",
        enemy_ruthlessness="wargame_ruthless",
        anti_tpk_policy="raw_no_intervention",
        anti_tpk_override=False,
    )


def evaluate_encounter_scaling(
    config: GmDifficultyConfig,
    *,
    base_threat_tier: int,
    party_tier: int,
    regional_band: tuple[int, int] = (1, 10),
    party_attrition_ratio: float = 1.0,
) -> EncounterScalingDecision:
    """Evaluate encounter threat & wave throttling strictly honoring RAW default."""
    if config.encounter_scaling == "static_raw":
        return EncounterScalingDecision(
            effective_threat_tier=base_threat_tier,
            minion_multiplier=1.0,
            suppress_reserve_wave=False,
            apply_worn_condition=False,
            note="Static World-Authentic (RAW): threat tier unmodified.",
        )

    if config.encounter_scaling == "bounded_regional_band":
        low, high = regional_band
        clamped = max(low, min(high, party_tier))
        return EncounterScalingDecision(
            effective_threat_tier=clamped,
            minion_multiplier=1.0,
            suppress_reserve_wave=False,
            apply_worn_condition=False,
            note=f"Bounded Regional Band [{low}..{high}] tuned to party tier {clamped}.",
        )

    suppress_wave = party_attrition_ratio < 0.45
    worn = base_threat_tier > party_tier + 2 and party_attrition_ratio < 0.6
    mult = 0.75 if party_attrition_ratio < 0.5 else 1.0
    return EncounterScalingDecision(
        effective_threat_tier=max(1, min(base_threat_tier, party_tier + 1)),
        minion_multiplier=mult,
        suppress_reserve_wave=suppress_wave,
        apply_worn_condition=worn,
        note="Party-Balanced Budget: adjusted waves & attrition levers.",
    )


def evaluate_behind_screen_roll(
    config: GmDifficultyConfig,
    *,
    is_boss: bool,
    is_lethal_crit: bool,
    consecutive_party_failures: int,
    would_instant_kill: bool,
    has_min_survivable_state: bool,
    survival_clamp_used: bool = False,
) -> BehindScreenRollDecision:
    """Apply RAW open dice or opt-in behind-the-screen mercy guards cleanly."""
    if config.roll_fudging_policy == "open_raw" or not config.fudge_rolls:
        return BehindScreenRollDecision(
            reveal_roll_breakdown=(config.roll_fudging_policy == "open_raw"),
            fudged=False,
            downgrade_crit=False,
            nudge_luck_delta=0,
            clamp_to_min_survivable=False,
            reason="Honest unmanipulated dice.",
        )

    if is_boss and not config.allow_boss_fudging:
        return BehindScreenRollDecision(
            reveal_roll_breakdown=False,
            fudged=False,
            downgrade_crit=False,
            nudge_luck_delta=0,
            clamp_to_min_survivable=False,
            reason="Boss protection disabled boss-fight roll fudging.",
        )

    downgrade = is_lethal_crit and not is_boss
    nudge = -2 if consecutive_party_failures >= 5 else 0
    clamp = would_instant_kill and has_min_survivable_state and (not survival_clamp_used)
    any_mod = downgrade or nudge != 0 or clamp
    return BehindScreenRollDecision(
        reveal_roll_breakdown=False,
        fudged=any_mod,
        downgrade_crit=downgrade,
        nudge_luck_delta=nudge,
        clamp_to_min_survivable=clamp,
        reason="Merciful GM Screen adjustment applied." if any_mod else "No adjustment needed.",
    )


def evaluate_blunder_and_hints(
    config: GmDifficultyConfig,
    *,
    target_threat_tier: int,
    party_tier: int,
    hazard_tags: Sequence[str] = (),
    hint_ladder: Sequence[str] = (),
    requested_stage: int = 0,
    turns_stalled: int = 0,
) -> HintAndWarningDecision:
    """Evaluate RAW-only checks vs opt-in blunder warnings & 3-stage hint reveals."""
    if config.hint_policy == "raw_checks_only":
        return HintAndWarningDecision(trigger_are_you_sure_warning=False)

    fatal_tags = set(hazard_tags) & {"lethal_hazard", "lethal_fall", "vacuum", "lava", "poison"}
    overmatched = (target_threat_tier - party_tier) >= config.lethality_warning_margin
    warn = (overmatched or bool(fatal_tags)) and config.hint_policy == "diegetic_nudges"
    warn_msg = (
        "Survival instincts warn that this action may prove fatal. Proceed anyway?" if warn else ""
    )

    stage = 0
    hint_text = ""
    if hint_ladder:
        if requested_stage > 0:
            stage = min(len(hint_ladder), requested_stage)
            hint_text = hint_ladder[stage - 1]
        elif (
            config.hint_policy == "diegetic_nudges" and turns_stalled >= config.stall_turn_threshold
        ):
            stage = 1
            hint_text = hint_ladder[0]

    return HintAndWarningDecision(
        trigger_are_you_sure_warning=warn,
        warning_message=warn_msg,
        hint_stage_revealed=stage,
        hint_text=hint_text,
    )


def evaluate_enemy_targeting_doctrine(
    config: GmDifficultyConfig,
    *,
    candidate_ids: Sequence[str],
    incapacitated_ids: Sequence[str] = (),
) -> EnemyTargetingDecision:
    """Determine enemy target prioritization & downed-target policy by doctrine."""
    downed = set(incapacitated_ids)
    standing = [cid for cid in candidate_ids if cid not in downed]
    downed_present = [cid for cid in candidate_ids if cid in downed]

    if config.enemy_ruthlessness == "wargame_ruthless":
        ordered = (*downed_present, *standing)
        confirm_downed = True
    elif config.enemy_ruthlessness in {"tabletop_cinematic", "pulp_forgiving"}:
        ordered = tuple(standing or downed_present)
        confirm_downed = False
    else:
        ordered = tuple(standing or downed_present)
        confirm_downed = False

    return EnemyTargetingDecision(
        doctrine=config.enemy_ruthlessness,
        ordered_target_ids=ordered,
        confirm_downed_targets=confirm_downed,
    )


def evaluate_anti_tpk(
    config: GmDifficultyConfig,
    *,
    incapacitated_ratio: float,
    enemies_intelligent: bool = True,
) -> AntiTpkDecision:
    """Evaluate TPK intervention strictly requiring opt-in anti_tpk_override=True."""
    if (
        incapacitated_ratio < 0.75
        or not config.anti_tpk_override
        or config.anti_tpk_policy == "raw_no_intervention"
    ):
        return AntiTpkDecision(
            intervened=False,
            policy=config.anti_tpk_policy,
            pivot_outcome="raw_resolve",
        )

    if config.anti_tpk_policy == "fail_forward_capture" and enemies_intelligent:
        return AntiTpkDecision(
            intervened=True,
            policy="fail_forward_capture",
            pivot_outcome="surrender_or_capture",
            narrative_cost="Captured without gear; triggers captivity/breakout scene.",
        )
    if config.anti_tpk_policy == "villain_objective_exit":
        return AntiTpkDecision(
            intervened=True,
            policy="villain_objective_exit",
            pivot_outcome="villain_exit_with_objective",
            narrative_cost="Antagonist seizes objective and escapes while survivors recover.",
        )
    return AntiTpkDecision(
        intervened=True,
        policy="diegetic_miracle_debt",
        pivot_outcome="patron_or_cavalry_debt",
        narrative_cost="Patron or allied patrol intervenes at a heavy narrative pact debt.",
    )
