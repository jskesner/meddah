"""Deterministic Topic-Chip, Disposition & SQLite FTS5 BM25 Dialogue Broker."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Sequence

from app.agents.contracts import (
    DialogueOutcomeSpec,
    DialogueReplyResult,
    DialogueSocialAction,
    DialogueTopicChip,
    DispositionTier,
    NpcDialogueProfile,
    NpcKnowledgeEntry,
)
from app.ruleset_vm.blocks import RulesetSchema
from app.ruleset_vm.module_registry import MeddahModuleManifest, ModuleProvides
from app.ruleset_vm.vm import SceneState, VmEvent, execute_action

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="deterministic_dialogue_broker",
    spec_section="1.3.2",
    label="Deterministic Topic-Chip & SQLite FTS5 Dialogue Broker",
    requires_primitives=(),
    provides=ModuleProvides(
        commands=("talk", "ask", "topics"),
        ui_panels=("DialogueTopicChips",),
        schema_blocks=("NpcDialogueProfile", "NpcKnowledgeEntry", "DialogueTopicChip"),
    ),
    scope="campaign",
    ai_dependency="none",
)

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")
_TIER_ORDER: dict[DispositionTier, int] = {
    "hostile": 0,
    "guarded": 1,
    "neutral": 2,
    "friendly": 3,
    "trusted": 4,
}
_SYNONYM_GROUPS: tuple[tuple[str, ...], ...] = (
    ("cult", "cultist", "cultists", "acolyte", "sect", "zealot"),
    ("fled", "escape", "escaped", "hide", "hidden", "hiding", "went"),
    ("lair", "hideout", "crypt", "vault", "ruins", "shrine", "quarry"),
    ("ship", "vessel", "boat", "skiff", "airship", "shuttle"),
    ("missing", "lost", "vanished", "disappeared", "apprentice"),
    ("merchant", "trader", "vendor", "shop", "barter", "trade"),
    ("guard", "watch", "patrol", "sentinel", "officer"),
    ("key", "sigil", "pass", "token", "badge", "credential"),
)


def _build_synonym_lookup() -> dict[str, tuple[str, ...]]:
    table: dict[str, tuple[str, ...]] = {}
    for group in _SYNONYM_GROUPS:
        for word in group:
            table[word] = group
    return table


_SYNONYMS = _build_synonym_lookup()


def disposition_tier_for_score(trust: int, respect: int, fear: int) -> DispositionTier:
    """Map numeric Trust/Respect/Fear matrix cleanly onto a 5-step DispositionTier."""
    composite = trust + (respect // 2) - (fear // 2)
    if composite <= -30:
        return "hostile"
    if composite <= -5:
        return "guarded"
    if composite < 20:
        return "neutral"
    if composite < 50:
        return "friendly"
    return "trusted"


def _expand_fts_terms(question: str) -> str | None:
    raw_tokens = [tok.lower() for tok in _TOKEN_RE.findall(question)]
    if not raw_tokens:
        return None
    expanded: list[str] = []
    seen: set[str] = set()
    for tok in raw_tokens:
        if tok in {"the", "where", "what", "who", "when", "about", "did", "is", "are", "to", "a"}:
            continue
        candidates = _SYNONYMS.get(tok, (tok,))
        for term in candidates:
            if term not in seen:
                seen.add(term)
                expanded.append(f"{term}*")
    if not expanded:
        expanded = [f"{tok}*" for tok in raw_tokens]
    return " OR ".join(expanded)


def _check_unlock(
    profile: NpcDialogueProfile,
    entry: NpcKnowledgeEntry,
    *,
    discovered_clues: frozenset[str],
    held_items: frozenset[str],
    deed_tags: frozenset[str],
) -> tuple[bool, str]:
    cur_tier = disposition_tier_for_score(profile.trust, profile.respect, profile.fear)
    if _TIER_ORDER[cur_tier] < _TIER_ORDER[entry.min_disposition_tier]:
        return (
            False,
            f"Requires '{entry.min_disposition_tier}' disposition (currently '{cur_tier}').",
        )
    for cid in entry.required_clue_ids:
        if cid not in discovered_clues:
            return False, f"Requires clue '{cid}'."
    for iid in entry.required_item_ids:
        if iid not in held_items:
            return False, f"Requires item '{iid}'."
    for tag in entry.required_deed_tags:
        if tag not in deed_tags:
            return False, f"Requires deed tag '{tag}'."
    if entry.required_clock_id:
        cur_clk = profile.persuasion_clocks.get(entry.required_clock_id, 0)
        if cur_clk < entry.required_clock_min:
            return (
                False,
                f"Requires persuasion progress '{entry.required_clock_id}' "
                f"({cur_clk}/{entry.required_clock_min}).",
            )
    return True, ""


class DeterministicDialogueBroker:
    """In-memory SQLite FTS5 BM25 & Topic-Chip dialogue engine operating at <5ms."""

    def __init__(self) -> None:
        self._profiles: dict[str, NpcDialogueProfile] = {}
        self._conn = sqlite3.connect(":memory:", check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._conn:
            self._conn.execute(
                """
                CREATE VIRTUAL TABLE npc_knowledge_fts
                USING fts5(npc_id UNINDEXED, entry_id UNINDEXED, topic_label, keywords, body)
                """
            )

    def close(self) -> None:
        """Release internal FTS5 database connection."""
        self._conn.close()

    def register_npc(self, profile: NpcDialogueProfile) -> NpcDialogueProfile:
        """Register or replace an NPC dialogue profile and index all knowledge entries."""
        self._profiles[profile.npc_id] = profile
        with self._conn:
            self._conn.execute(
                "DELETE FROM npc_knowledge_fts WHERE npc_id = ?",
                (profile.npc_id,),
            )
            for entry in profile.knowledge_entries:
                self._conn.execute(
                    "INSERT INTO npc_knowledge_fts "
                    "(npc_id, entry_id, topic_label, keywords, body) VALUES (?, ?, ?, ?, ?)",
                    (
                        profile.npc_id,
                        entry.entry_id,
                        entry.topic_label,
                        " ".join(entry.keywords),
                        entry.default_response,
                    ),
                )
        return profile

    def get_profile(self, npc_id: str) -> NpcDialogueProfile:
        """Return registered NPC profile or raise KeyError."""
        profile = self._profiles.get(npc_id)
        if profile is None:
            raise KeyError(f"Unknown dialogue NPC '{npc_id}'")
        return profile

    def _apply_outcome(
        self,
        profile: NpcDialogueProfile,
        outcome: DialogueOutcomeSpec,
    ) -> NpcDialogueProfile:
        clocks = dict(profile.persuasion_clocks)
        if outcome.advance_clock_id and outcome.advance_clock_delta != 0:
            clocks[outcome.advance_clock_id] = max(
                0, clocks.get(outcome.advance_clock_id, 0) + outcome.advance_clock_delta
            )
        updated = profile.model_copy(
            update={
                "trust": profile.trust + outcome.trust_delta,
                "respect": profile.respect + outcome.respect_delta,
                "fear": profile.fear + outcome.fear_delta,
                "persuasion_clocks": clocks,
            }
        )
        self._profiles[profile.npc_id] = updated
        return updated

    def list_topic_chips(
        self,
        npc_id: str,
        *,
        discovered_clues: Sequence[str] = (),
        held_items: Sequence[str] = (),
        deed_tags: Sequence[str] = (),
    ) -> list[DialogueTopicChip]:
        """Return ordered topic, rumor & social-contest chips with unlock status."""
        profile = self.get_profile(npc_id)
        clues = frozenset(discovered_clues)
        items = frozenset(held_items)
        deeds = frozenset(deed_tags)

        chips: list[DialogueTopicChip] = []
        for entry in profile.knowledge_entries:
            unlocked, reason = _check_unlock(
                profile,
                entry,
                discovered_clues=clues,
                held_items=items,
                deed_tags=deeds,
            )
            chips.append(
                DialogueTopicChip(
                    entry_id=entry.entry_id,
                    label=entry.topic_label,
                    is_rumor=entry.is_rumor,
                    unlocked=unlocked,
                    lock_reason=reason,
                )
            )

        for social_kind in ("persuade", "intimidate", "deceive", "bribe"):
            action_key: DialogueSocialAction = social_kind
            if action_key in profile.social_action_bindings:
                chips.append(
                    DialogueTopicChip(
                        entry_id=f"social:{social_kind}",
                        label=social_kind.title(),
                        unlocked=True,
                        social_action=action_key,
                    )
                )
        return chips

    def select_topic_chip(
        self,
        npc_id: str,
        entry_id: str,
        *,
        discovered_clues: Sequence[str] = (),
        held_items: Sequence[str] = (),
        deed_tags: Sequence[str] = (),
    ) -> DialogueReplyResult:
        """Activate a topic chip, enforce gates, select disposition text & apply outcomes."""
        profile = self.get_profile(npc_id)
        entry = next((e for e in profile.knowledge_entries if e.entry_id == entry_id), None)
        if entry is None:
            raise KeyError(f"NPC '{npc_id}' has no topic entry '{entry_id}'")

        tier = disposition_tier_for_score(profile.trust, profile.respect, profile.fear)
        unlocked, reason = _check_unlock(
            profile,
            entry,
            discovered_clues=frozenset(discovered_clues),
            held_items=frozenset(held_items),
            deed_tags=frozenset(deed_tags),
        )
        if not unlocked:
            return DialogueReplyResult(
                npc_id=profile.npc_id,
                npc_name=profile.name,
                matched_entry_id=entry.entry_id,
                disposition_tier=tier,
                reply_text=f"{profile.name} holds back ({reason})",
                matched_via="fallback",
                trust_after=profile.trust,
                respect_after=profile.respect,
                fear_after=profile.fear,
            )

        reply = entry.responses_by_tier.get(tier, entry.default_response)
        updated = self._apply_outcome(profile, entry.outcome)
        new_tier = disposition_tier_for_score(updated.trust, updated.respect, updated.fear)
        return DialogueReplyResult(
            npc_id=updated.npc_id,
            npc_name=updated.name,
            matched_entry_id=entry.entry_id,
            disposition_tier=new_tier,
            reply_text=reply,
            matched_via="topic_chip",
            trust_after=updated.trust,
            respect_after=updated.respect,
            fear_after=updated.fear,
            outcome=entry.outcome,
        )

    def ask_freeform(
        self,
        npc_id: str,
        question: str,
        *,
        discovered_clues: Sequence[str] = (),
        held_items: Sequence[str] = (),
        deed_tags: Sequence[str] = (),
    ) -> DialogueReplyResult:
        """Match freeform player speech via FTS5 BM25 + synonym stems in <5ms."""
        profile = self.get_profile(npc_id)
        tier = disposition_tier_for_score(profile.trust, profile.respect, profile.fear)
        fts_expr = _expand_fts_terms(question)
        clues = frozenset(discovered_clues)
        items = frozenset(held_items)
        deeds = frozenset(deed_tags)

        if fts_expr is not None:
            rows = self._conn.execute(
                """
                SELECT entry_id FROM npc_knowledge_fts
                WHERE npc_id = ? AND npc_knowledge_fts MATCH ?
                ORDER BY bm25(npc_knowledge_fts)
                LIMIT 10
                """,
                (npc_id, fts_expr),
            ).fetchall()
            entry_map = {e.entry_id: e for e in profile.knowledge_entries}
            for row in rows:
                entry = entry_map.get(str(row["entry_id"]))
                if entry is None:
                    continue
                unlocked, _ = _check_unlock(
                    profile,
                    entry,
                    discovered_clues=clues,
                    held_items=items,
                    deed_tags=deeds,
                )
                if not unlocked:
                    continue
                reply = entry.responses_by_tier.get(tier, entry.default_response)
                updated = self._apply_outcome(profile, entry.outcome)
                new_tier = disposition_tier_for_score(updated.trust, updated.respect, updated.fear)
                return DialogueReplyResult(
                    npc_id=updated.npc_id,
                    npc_name=updated.name,
                    matched_entry_id=entry.entry_id,
                    disposition_tier=new_tier,
                    reply_text=reply,
                    matched_via="fts5_query",
                    trust_after=updated.trust,
                    respect_after=updated.respect,
                    fear_after=updated.fear,
                    outcome=entry.outcome,
                )

        bark = profile.unknown_topic_barks.get(
            profile.temperament, "I don't know anything useful about that."
        )
        return DialogueReplyResult(
            npc_id=profile.npc_id,
            npc_name=profile.name,
            disposition_tier=tier,
            reply_text=bark,
            matched_via="fallback",
            trust_after=profile.trust,
            respect_after=profile.respect,
            fear_after=profile.fear,
        )

    def react_to_social_valence(
        self,
        npc_id: str,
        valence_tags: Sequence[str],
    ) -> DialogueReplyResult:
        """Apply deterministic disposition shifts & reactions to mud_parser emote valences."""
        profile = self.get_profile(npc_id)
        tags = set(valence_tags)
        trust_delta = 0
        respect_delta = 0
        fear_delta = 0
        reply = f"{profile.name} watches you carefully."

        if "respectful_greeting" in tags:
            trust_delta, respect_delta = 3, 4
            reply = f"{profile.name} returns your nod with measured courtesy."
        elif "hostile_intimidation" in tags:
            trust_delta, fear_delta = -6, 6
            reply = f"{profile.name}'s jaw tightens under the veiled threat."
        elif "affectionate_comfort" in tags:
            trust_delta = 5
            reply = f"{profile.name}'s posture softens slightly at the gesture."
        elif "sarcastic_taunt" in tags:
            trust_delta, respect_delta = -4, -3
            reply = f"{profile.name} narrows their eyes at your sharp remark."
        elif "submissive_plea" in tags:
            respect_delta, trust_delta = -1, 2
            reply = f"{profile.name} listens, weighing your sincerity."

        updated = self._apply_outcome(
            profile,
            DialogueOutcomeSpec(
                trust_delta=trust_delta,
                respect_delta=respect_delta,
                fear_delta=fear_delta,
            ),
        )
        new_tier = disposition_tier_for_score(updated.trust, updated.respect, updated.fear)
        return DialogueReplyResult(
            npc_id=updated.npc_id,
            npc_name=updated.name,
            disposition_tier=new_tier,
            reply_text=reply,
            matched_via="social_valence",
            trust_after=updated.trust,
            respect_after=updated.respect,
            fear_after=updated.fear,
        )

    def attempt_social_contest(
        self,
        npc_id: str,
        social_action: DialogueSocialAction,
        *,
        ruleset: RulesetSchema,
        state: SceneState,
        actor_id: str,
        clock_id: str | None = None,
    ) -> tuple[DialogueReplyResult, SceneState, tuple[VmEvent, ...]]:
        """Execute bound ruleset social check through Layer-0 VM & advance persuasion clock."""
        profile = self.get_profile(npc_id)
        bound_action_id = profile.social_action_bindings.get(social_action)
        cur_state = state
        emitted: tuple[VmEvent, ...] = ()
        succeeded = False

        if bound_action_id and bound_action_id in ruleset.actions:
            act_block = ruleset.actions[bound_action_id]
            target_arg = npc_id if act_block.requires_target and npc_id in state.entities else None
            if act_block.requires_target and target_arg is None:
                others = [eid for eid in sorted(state.entities) if eid != actor_id]
                target_arg = others[0] if others else None
            res = execute_action(
                ruleset, cur_state, actor_id, bound_action_id, target_id=target_arg
            )
            cur_state = res.state
            emitted = res.events
            tier_label = (res.roll_result.tier_id or "").lower() if res.roll_result else "success"
            succeeded = not any(w in tier_label for w in ("fail", "miss", "fumble", "glitch"))
        else:
            tier_now = disposition_tier_for_score(profile.trust, profile.respect, profile.fear)
            succeeded = _TIER_ORDER[tier_now] >= _TIER_ORDER["neutral"]

        target_clock = clock_id or f"{social_action}_clock"
        if succeeded:
            outcome = DialogueOutcomeSpec(
                trust_delta=8 if social_action != "intimidate" else -4,
                respect_delta=6,
                fear_delta=10 if social_action == "intimidate" else 0,
                advance_clock_id=target_clock,
                advance_clock_delta=1,
            )
            reply = f"{profile.name} concedes your {social_action} attempt."
        else:
            outcome = DialogueOutcomeSpec(trust_delta=-5, respect_delta=-2)
            reply = f"{profile.name} refuses to be swayed by your {social_action}."

        updated = self._apply_outcome(profile, outcome)
        new_tier = disposition_tier_for_score(updated.trust, updated.respect, updated.fear)
        return (
            DialogueReplyResult(
                npc_id=updated.npc_id,
                npc_name=updated.name,
                disposition_tier=new_tier,
                reply_text=reply,
                matched_via="social_contest",
                trust_after=updated.trust,
                respect_after=updated.respect,
                fear_after=updated.fear,
                outcome=outcome,
            ),
            cur_state,
            emitted,
        )
