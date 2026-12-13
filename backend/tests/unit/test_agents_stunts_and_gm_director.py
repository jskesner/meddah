"""Unit tests for Improvised Stunt Resolver, Solo Oracle & DeterministicGmDirector."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.agents import (
    AGENTS_PHASE4A_MODULE_MANIFESTS,
    DeterministicDialogueBroker,
    DeterministicGmDirector,
    NpcDialogueProfile,
    NpcKnowledgeEntry,
    match_freeform_intent,
    resolve_improvised_stunt,
    roll_fate_oracle,
    roll_meaning_table,
)
from app.ingestion import CompendiumEntry, CompendiumIndex, SourceCitation
from app.ruleset_vm import (
    EntityState,
    ModuleRegistry,
    RulesetSchema,
    initialize_scene_state,
    replay_events,
    state_hash,
)
from app.ruleset_vm.rng import DeterministicRngStream
from app.world_gen import (
    CampaignWorldOverlay,
    WorldNode,
    WorldTemplate,
    evaluate_chronology,
)


def _load_ruleset(folder: str, name: str) -> RulesetSchema:
    path = Path(__file__).resolve().parents[3] / "sample_rulesets" / folder / name / "ruleset.json"
    return RulesetSchema.model_validate(json.loads(path.read_text(encoding="utf-8")))


@pytest.mark.zero_ai
def test_improvised_stunt_across_rulesets_and_replay_parity() -> None:
    """Verify creative stunts never return Unknown Command and replay_events matches bit-for-bit."""
    for folder, name in (
        ("showcase", "classic_d20_fantasy"),
        ("showcase", "grimdark_d100_investigative"),
        ("showcase", "narrative_2d6_clocks"),
        ("conformance", "rules_light_narrative"),
    ):
        ruleset = _load_ruleset(folder, name)
        pc = EntityState(
            entity_id="pc_hero",
            name="Kira",
            is_player_controlled=True,
            pools=dict.fromkeys(ruleset.resource_pools, 12),
        )
        foe = EntityState(
            entity_id="npc_foe",
            name="Warden",
            is_player_controlled=False,
            pools=dict.fromkeys(ruleset.resource_pools, 12),
        )
        init = initialize_scene_state(ruleset, f"sc_{name}", [pc, foe], scene_seed="stunt_seed")
        prompt = match_freeform_intent(
            ruleset,
            pc,
            "swing from the chandelier and kick the warden into the brazier",
            target_entity_id="npc_foe",
            obstacle_dc=10,
        )
        assert prompt.is_improvised_stunt is True
        assert len(prompt.available_outcomes) == 4

        cur = init
        emitted_all = []
        for outcome in (
            "create_advantage",
            "traverse_obstacle",
            "inflict_condition",
            "improvised_damage_push",
        ):
            res = resolve_improvised_stunt(
                ruleset,
                cur,
                prompt,
                chosen_outcome=outcome,
                actor_seat_id="seat_p1",
            )
            cur = res.scene_state
            emitted_all.extend(res.events)

        replayed = replay_events(ruleset, init, emitted_all)
        assert state_hash(replayed) == state_hash(cur)


@pytest.mark.zero_ai
def test_solo_oracle_and_five_domain_gm_director() -> None:
    """Verify Mythic Fate Oracle, Meaning Table & all 5 Co-GM Matrix domains in Zero-AI mode."""
    # Register all Phase 4A manifests in ModuleRegistry
    reg = ModuleRegistry()
    for manifest in AGENTS_PHASE4A_MODULE_MANIFESTS:
        reg.register(manifest)
        reg.set_enabled(manifest.module_id, True)
    light_rules = _load_ruleset("conformance", "rules_light_narrative")
    for manifest in AGENTS_PHASE4A_MODULE_MANIFESTS:
        assert (
            reg.resolve_status(manifest.module_id, light_rules.declared_primitives).state
            == "active"
        )

    rng = DeterministicRngStream("oracle_seed", "solo_fate")
    meaning = roll_meaning_table(rng)
    assert meaning.action
    assert meaning.theme
    assert meaning.descriptor
    assert meaning.twist

    saw_complication = False
    for idx in range(40):
        f_rng = DeterministicRngStream(f"fate_{idx}", "solo")
        res = roll_fate_oracle(
            "Are guards guarding the inner postern?",
            odds="likely",
            chaos_factor=8,
            rng=f_rng,
        )
        assert 1 <= res.roll_d100 <= 100
        if res.complication_triggered:
            saw_complication = True
            assert res.complication_focus is not None
            assert res.meaning_action is not None
    assert saw_complication is True

    director = DeterministicGmDirector()
    world = WorldTemplate(
        world_id="w_dir",
        name="Director Reach",
        nodes={
            "harbor": WorldNode(
                node_id="harbor",
                name="Fog Harbor",
                scale=4,
                description="Wet timber piers stretch into salt mist.",
            ),
            "quarry_stub": WorldNode(
                node_id="quarry_stub",
                name="Old Quarry",
                scale=4,
                is_stub=True,
                stub_hook="Flooded stone pit buzzing with lanterns.",
            ),
        },
    )
    snap = evaluate_chronology(world, 50_000)

    # Domain 1: Scene description
    d1 = director.narrate_scene(world.nodes["harbor"], snap, visible_entities=("Mara",))
    assert d1.executed is True
    assert "Wet timber piers" in d1.narrative_text
    assert "Present: Mara." in d1.narrative_text

    # Domain 2: NPC Dialogue
    broker = DeterministicDialogueBroker()
    broker.register_npc(
        NpcDialogueProfile(
            npc_id="npc_lookout",
            name="Tamsin",
            knowledge_entries=(
                NpcKnowledgeEntry(
                    entry_id="k_pier",
                    topic_label="Pier Watch",
                    keywords=("pier", "watch", "boats"),
                    default_response="Only two skiffs crossed the chain tonight.",
                ),
            ),
        )
    )
    d2 = director.handle_dialogue(broker, "npc_lookout", "What happened on the pier?")
    assert d2.executed is True
    assert d2.dialogue_reply is not None
    assert "skiffs" in d2.dialogue_reply.reply_text
    broker.close()

    # Domain 3: Tactical utility scorer & combat template narration
    d20 = _load_ruleset("showcase", "classic_d20_fantasy")
    hero = EntityState(entity_id="pc_1", name="Rowan", is_player_controlled=True)
    warden = EntityState(entity_id="npc_1", name="Crypt Sentinel", is_player_controlled=False)
    combat_state = initialize_scene_state(d20, "c_scene", [hero, warden], scene_seed="t_seed")
    d3 = director.recommend_tactical_turn(d20, combat_state, "npc_1")
    assert d3.executed is True
    assert len(d3.tactical_recommendations) >= 1

    # Domain 4: Rules Oracle FTS5 lookup
    with CompendiumIndex(":memory:") as idx:
        idx.upsert_entry(
            CompendiumEntry(
                entry_id="rule_cover",
                title="Three-Quarters Cover",
                body=(
                    "Arrow slits and battlements grant three-quarters cover against ranged strikes."
                ),
                tags=("cover", "ranged"),
                citation=SourceCitation(
                    source_name="Core Rules SRD",
                    source_kind="markdown",
                    page_number=42,
                ),
                content_hash="hash_cover",
            )
        )
        d4 = director.query_rules_oracle(idx, "cover ranged")
        assert d4.executed is True
        assert len(d4.citations) == 1
        assert "Three-Quarters Cover" in d4.citations[0]

    # Domain 5: Procedural JIT expansion
    ov = CampaignWorldOverlay(campaign_id="camp_d", base_world_id=world.world_id)
    d5, next_ov = director.expand_world_stub(world, ov, "quarry_stub", seed="dir_jit")
    assert d5.executed is True
    assert d5.expanded_node_id == "quarry_stub"
    assert next_ov.node_overrides["quarry_stub"].is_stub is False

    # Domain mode toggle (suggest_whisper & off) + freeform proposal check
    director.set_domain_mode("world_generation", "off")
    d5_off, unchanged_ov = director.expand_world_stub(world, ov, "quarry_stub", seed="dir_jit")
    assert d5_off.executed is False
    assert unchanged_ov == ov

    prop_res = director.propose_player_check(
        d20,
        hero,
        "leap across the flooded pit",
        target_entity_id="npc_1",
    )
    assert prop_res.roll_proposal is not None
    assert prop_res.roll_proposal.is_improvised_stunt is True
