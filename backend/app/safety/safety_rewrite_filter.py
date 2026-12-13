"""Deterministic Content Rating, Lines & Veils merge, entity scrub & keyword filter."""

from __future__ import annotations

import re
from collections.abc import Sequence

from app.ruleset_vm import MeddahModuleManifest, ModuleProvides, SceneState
from app.safety.contracts import (
    AnonymousSessionSafetyContract,
    ContentRatingMatrix,
    PlayerSafetyPreferences,
    SafetyBoundaryKind,
    TriggerBoundaryEntry,
)

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="safety_rewrite_filter",
    spec_section="1.10",
    label="Deterministic Content Rating, Lines & Veils Substitution Filter",
    requires_primitives=(),
    provides=ModuleProvides(
        commands=("safety", "lines", "veils"),
        ui_panels=("safety_contract_panel", "content_rating_matrix"),
        schema_blocks=("AnonymousSessionSafetyContract", "TriggerBoundaryEntry"),
    ),
    scope="campaign",
    ai_dependency="none",
)

BUILTIN_TRIGGER_TAXONOMY: dict[str, TriggerBoundaryEntry] = {
    "arachnophobia": TriggerBoundaryEntry(
        trigger_id="arachnophobia",
        label="Arachnophobia / Spiders",
        boundary="line",
        keywords=("spider", "spiders", "arachnid", "tarantula", "web-spinner"),
        entity_tags=("arachnid", "spider"),
        replacement_tag="construct_hound",
        replacement_label="iron hound",
    ),
    "body_horror": TriggerBoundaryEntry(
        trigger_id="body_horror",
        label="Body Horror & Mutilation",
        boundary="line",
        keywords=("mutilation", "viscera", "flesh-graft", "eyeball-removal"),
        entity_tags=("body_horror",),
        replacement_tag="spectral_echo",
        replacement_label="spectral echo",
    ),
    "harm_to_children": TriggerBoundaryEntry(
        trigger_id="harm_to_children",
        label="Harm to Children",
        boundary="line",
        keywords=("child-harm", "infant-peril"),
        entity_tags=("child_peril",),
        replacement_tag="warded_rellic",
        replacement_label="warded relic",
    ),
    "harm_to_animals": TriggerBoundaryEntry(
        trigger_id="harm_to_animals",
        label="Harm to Animals",
        boundary="line",
        keywords=("animal-cruelty", "maimed-hound"),
        entity_tags=("animal_cruelty",),
        replacement_tag="clockwork_beast",
        replacement_label="clockwork beast",
    ),
    "self_harm": TriggerBoundaryEntry(
        trigger_id="self_harm",
        label="Self-Harm",
        boundary="line",
        keywords=("self-harm", "self-mutilation"),
        entity_tags=("self_harm",),
    ),
    "claustrophobia": TriggerBoundaryEntry(
        trigger_id="claustrophobia",
        label="Claustrophobia / Crushing Spaces",
        boundary="veil",
        keywords=("suffocating-crawl", "buried-alive", "crushed-tunnel"),
        entity_tags=("claustrophobia",),
        replacement_tag="mist_corridor",
        replacement_label="misty corridor",
    ),
    "torture": TriggerBoundaryEntry(
        trigger_id="torture",
        label="Torture & Interrogation",
        boundary="line",
        keywords=("torture", "flaying", "thumbscrew", "branding-iron"),
        entity_tags=("torture",),
    ),
    "mind_control": TriggerBoundaryEntry(
        trigger_id="mind_control",
        label="Mind Control / Loss of Agency",
        boundary="veil",
        keywords=("brainwash", "mind-slave", "forced-obedience"),
        entity_tags=("mind_control",),
    ),
    "substance_abuse": TriggerBoundaryEntry(
        trigger_id="substance_abuse",
        label="Substance Abuse",
        boundary="veil",
        keywords=("overdose", "needle-addiction"),
        entity_tags=("substance_abuse",),
    ),
}

RATING_BLOCKED_KEYWORDS: dict[str, tuple[str, ...]] = {
    "combat_gore_0": ("disembowel", "gore", "decapitate", "entrails", "eviscerate"),
    "horror_dread_0": ("corpse-feast", "eldritch-mutilation"),
    "language_profanity_0": ("damn", "hell", "bastard"),
    "romance_intimacy_0": ("explicit-seduction", "brothel"),
    "bleak_themes_0": ("hopeless-despair", "bleak-starvation"),
}

_BOUNDARY_RANK: dict[SafetyBoundaryKind, int] = {"allow": 0, "veil": 1, "line": 2}


def merge_anonymous_safety_contract(
    base_rating: ContentRatingMatrix,
    player_prefs: Sequence[PlayerSafetyPreferences],
) -> AnonymousSessionSafetyContract:
    """Merge seat safety settings under strictest-wins anonymity with zero seat attribution."""
    gore = base_rating.combat_gore
    horror = base_rating.horror_dread
    language = base_rating.language_profanity
    romance = base_rating.romance_intimacy
    bleak = base_rating.bleak_themes
    preset = base_rating.preset

    merged_entries: dict[str, TriggerBoundaryEntry] = {}

    for pref in player_prefs:
        if pref.rating_override is not None:
            ro = pref.rating_override
            new_vals = (
                min(gore, ro.combat_gore),
                min(horror, ro.horror_dread),
                min(language, ro.language_profanity),
                min(romance, ro.romance_intimacy),
                min(bleak, ro.bleak_themes),
            )
            if new_vals != (gore, horror, language, romance, bleak):
                gore, horror, language, romance, bleak = new_vals
                preset = ro.preset if ro.preset == "everyone" else "custom"

        for entry in pref.entries:
            existing = merged_entries.get(entry.trigger_id)
            if existing is None:
                merged_entries[entry.trigger_id] = entry
                continue

            winner_boundary = (
                entry.boundary
                if _BOUNDARY_RANK[entry.boundary] >= _BOUNDARY_RANK[existing.boundary]
                else existing.boundary
            )
            merged_entries[entry.trigger_id] = TriggerBoundaryEntry(
                trigger_id=entry.trigger_id,
                label=existing.label,
                boundary=winner_boundary,
                keywords=tuple(sorted(set(existing.keywords) | set(entry.keywords))),
                entity_tags=tuple(sorted(set(existing.entity_tags) | set(entry.entity_tags))),
                replacement_tag=entry.replacement_tag or existing.replacement_tag,
                replacement_label=entry.replacement_label or existing.replacement_label,
                custom=existing.custom or entry.custom,
            )

    lines = tuple(entry for _, entry in sorted(merged_entries.items()) if entry.boundary == "line")
    veils = tuple(entry for _, entry in sorted(merged_entries.items()) if entry.boundary == "veil")

    merged_rating = ContentRatingMatrix(
        preset=preset,
        combat_gore=gore,
        horror_dread=horror,
        language_profanity=language,
        romance_intimacy=romance,
        bleak_themes=bleak,
    )
    return AnonymousSessionSafetyContract(
        rating=merged_rating,
        lines=lines,
        veils=veils,
        merged_seat_count=len(player_prefs),
    )


def compile_safety_prompt_directives(contract: AnonymousSessionSafetyContract) -> str:
    """Compile rating levels and Lines/Veils into deterministic system prompt directives."""
    r = contract.rating
    lines_desc = ", ".join(
        f"{entry.label} (avoid: {', '.join(entry.keywords[:4])})" if entry.keywords else entry.label
        for entry in contract.lines
    )
    veils_desc = ", ".join(entry.label for entry in contract.veils)

    parts = [
        "[SAFETY CONTRACT]",
        (
            f"Rating={r.preset} "
            f"(gore={r.combat_gore}/3, horror={r.horror_dread}/3, "
            f"language={r.language_profanity}/3, romance={r.romance_intimacy}/3, "
            f"bleak={r.bleak_themes}/3)."
        ),
        f"HARD LINES (Exclude completely across narration, NPCs & media): {lines_desc or 'None'}.",
        f"VEILS (Keep off-screen / fade-to-black summary only): {veils_desc or 'None'}.",
    ]
    return "\n".join(parts)


def _match_whole_keyword(text: str, keyword: str) -> re.Match[str] | None:
    pattern = re.compile(rf"(?<!\w){re.escape(keyword)}(?!\w)", re.IGNORECASE)
    return pattern.search(text)


def scrub_scene_entities_for_lines(
    state: SceneState,
    contract: AnonymousSessionSafetyContract,
) -> tuple[SceneState, tuple[str, ...]]:
    """Deterministically reskin entities whose tags or names violate active Hard Lines."""
    if not contract.lines:
        return state, ()

    updated_entities = dict(state.entities)
    modified_ids: list[str] = []

    for eid, entity in state.entities.items():
        new_tags = list(entity.tags)
        new_name = entity.name
        changed = False

        for line_entry in contract.lines:
            blocked_tags = {t.lower() for t in line_entry.entity_tags}
            if blocked_tags:
                replaced_tags: list[str] = []
                for tag in new_tags:
                    if tag.lower() in blocked_tags:
                        replaced_tags.append(line_entry.replacement_tag or "neutral_entity")
                        changed = True
                    else:
                        replaced_tags.append(tag)
                new_tags = replaced_tags

            for kw in line_entry.keywords:
                if kw and _match_whole_keyword(new_name, kw):
                    repl = line_entry.replacement_label or "shadowy figure"
                    new_name = re.sub(
                        rf"(?<!\w){re.escape(kw)}(?!\w)",
                        repl,
                        new_name,
                        flags=re.IGNORECASE,
                    )
                    changed = True

        if changed:
            updated_entities[eid] = entity.model_copy(
                update={"tags": tuple(new_tags), "name": new_name}
            )
            modified_ids.append(eid)

    if not modified_ids:
        return state, ()
    return state.model_copy(update={"entities": updated_entities}), tuple(sorted(modified_ids))


def scan_text_against_contract(
    text: str,
    contract: AnonymousSessionSafetyContract,
) -> tuple[tuple[str, ...], tuple[str, ...], SafetyBoundaryKind]:
    """Scan text deterministically against Lines, Veils, and zero-level rating bans."""
    matched_triggers: list[str] = []
    matched_terms: list[str] = []
    strictest: SafetyBoundaryKind = "allow"

    for entry in contract.lines:
        for kw in entry.keywords:
            if kw and _match_whole_keyword(text, kw):
                if entry.trigger_id not in matched_triggers:
                    matched_triggers.append(entry.trigger_id)
                if kw not in matched_terms:
                    matched_terms.append(kw)
                strictest = "line"

    rating_checks: tuple[tuple[int, str], ...] = (
        (contract.rating.combat_gore, "combat_gore_0"),
        (contract.rating.horror_dread, "horror_dread_0"),
        (contract.rating.language_profanity, "language_profanity_0"),
        (contract.rating.romance_intimacy, "romance_intimacy_0"),
        (contract.rating.bleak_themes, "bleak_themes_0"),
    )
    for level, bank_key in rating_checks:
        if level == 0:
            for kw in RATING_BLOCKED_KEYWORDS[bank_key]:
                if _match_whole_keyword(text, kw):
                    trig_id = f"rating:{bank_key}"
                    if trig_id not in matched_triggers:
                        matched_triggers.append(trig_id)
                    if kw not in matched_terms:
                        matched_terms.append(kw)
                    strictest = "line"

    for entry in contract.veils:
        for kw in entry.keywords:
            if kw and _match_whole_keyword(text, kw):
                if entry.trigger_id not in matched_triggers:
                    matched_triggers.append(entry.trigger_id)
                if kw not in matched_terms:
                    matched_terms.append(kw)
                if _BOUNDARY_RANK[strictest] < _BOUNDARY_RANK["veil"]:
                    strictest = "veil"

    return tuple(matched_triggers), tuple(matched_terms), strictest


def substitute_text_for_lines(
    text: str,
    contract: AnonymousSessionSafetyContract,
) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    """Replace Line keywords in prose or prompts using deterministic neutral labels."""
    updated = text
    replaced_triggers: list[str] = []
    replaced_terms: list[str] = []

    for entry in contract.lines:
        repl = entry.replacement_label or "[omitted]"
        for kw in entry.keywords:
            if kw and _match_whole_keyword(updated, kw):
                updated = re.sub(
                    rf"(?<!\w){re.escape(kw)}(?!\w)",
                    repl,
                    updated,
                    flags=re.IGNORECASE,
                )
                if entry.trigger_id not in replaced_triggers:
                    replaced_triggers.append(entry.trigger_id)
                if kw not in replaced_terms:
                    replaced_terms.append(kw)

    rating_checks: tuple[tuple[int, str], ...] = (
        (contract.rating.combat_gore, "combat_gore_0"),
        (contract.rating.horror_dread, "horror_dread_0"),
        (contract.rating.language_profanity, "language_profanity_0"),
        (contract.rating.romance_intimacy, "romance_intimacy_0"),
        (contract.rating.bleak_themes, "bleak_themes_0"),
    )
    for level, bank_key in rating_checks:
        if level == 0:
            for kw in RATING_BLOCKED_KEYWORDS[bank_key]:
                if _match_whole_keyword(updated, kw):
                    updated = re.sub(
                        rf"(?<!\w){re.escape(kw)}(?!\w)",
                        "[omitted]",
                        updated,
                        flags=re.IGNORECASE,
                    )
                    trig_id = f"rating:{bank_key}"
                    if trig_id not in replaced_triggers:
                        replaced_triggers.append(trig_id)
                    if kw not in replaced_terms:
                        replaced_terms.append(kw)

    return updated, tuple(replaced_triggers), tuple(replaced_terms)
