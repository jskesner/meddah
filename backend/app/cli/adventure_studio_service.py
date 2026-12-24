"""Layer-4 Adventure Module Authoring Studio service, linter & compendium bridge."""

from __future__ import annotations

import json
import re
from collections import deque
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from app.agents.quest_director import (
    MysteryClueMatrix,
    QuestGraph,
    lint_quest_graphs,
)
from app.cli.models import AdventureModuleSpec
from app.cli.starter_adventure import build_neutral_sandbox_adventure
from app.cli.world_studio_helpers import estimate_encounter_threat
from app.ingestion import CompendiumCategory, CompendiumEntry, CompendiumIndex
from app.mud_parser import ChannelPreset, LanguageBlock
from app.ruleset_vm import CreationGraphSpec, EntityState, RulesetSchema
from app.vtt import SpatialSceneMap

if TYPE_CHECKING:
    from app.cli.campaign_store import HeadlessLibraryStore

_SAFE_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$")


def _safe_module_id(raw: str) -> str:
    cleaned = raw.strip()
    if not _SAFE_ID_RE.match(cleaned):
        raise ValueError(
            f"Invalid module_id '{raw}'. Use 1-80 alphanumeric, '_' or '-' characters."
        )
    return cleaned


class AdventureStudioService:
    """Manages user-authored and bundled showcase adventure modules (pre-game & live)."""

    def __init__(self, store: HeadlessLibraryStore) -> None:
        self.store = store

    def _adventures_dir(self) -> Path:
        adv_dir = self.store.adventures_dir
        adv_dir.mkdir(parents=True, exist_ok=True)
        return adv_dir

    def _summarize_file(self, path: Path, source: str) -> dict[str, object] | None:
        try:
            adv = AdventureModuleSpec.model_validate_json(path.read_text(encoding="utf-8"))
        except Exception:
            return None
        return {
            "module_id": adv.module_id,
            "title": adv.title,
            "subtitle": adv.subtitle,
            "ruleset_id": adv.ruleset_id,
            "source": source,
            "room_count": len(adv.rooms),
            "npc_count": len(adv.npcs),
            "item_count": len(adv.items),
            "quest_count": len(adv.quest_graphs) or len(adv.quest_stages),
            "path": str(path),
        }

    def list_adventures(self, ruleset_id: str | None = None) -> list[dict[str, object]]:
        """List all user-authored and bundled showcase adventures."""
        items: list[dict[str, object]] = []
        adv_dir = self._adventures_dir()
        for fpath in sorted(adv_dir.glob("*.adventure.json")):
            summary = self._summarize_file(fpath, "user")
            if summary is not None:
                items.append(summary)

        if self.store.sample_rulesets_dir is not None:
            showcase_root = self.store.sample_rulesets_dir / "showcase"
            if showcase_root.is_dir():
                for adv_path in sorted(showcase_root.glob("*/adventure.json")):
                    summary = self._summarize_file(adv_path, "showcase")
                    if summary is not None:
                        items.append(summary)

        if ruleset_id and ruleset_id.strip():
            target = ruleset_id.strip()
            items = [it for it in items if it["ruleset_id"] == target]

        items.sort(key=lambda x: (0 if x["source"] == "user" else 1, str(x["title"]).lower()))
        return items

    def _find_adventure_path(self, module_id: str) -> tuple[Path, str] | None:
        safe = _safe_module_id(module_id)
        user_path = self._adventures_dir() / f"{safe}.adventure.json"
        if user_path.is_file():
            return user_path, "user"
        if self.store.sample_rulesets_dir is not None:
            showcase_root = self.store.sample_rulesets_dir / "showcase"
            if showcase_root.is_dir():
                for adv_path in sorted(showcase_root.glob("*/adventure.json")):
                    try:
                        raw = json.loads(adv_path.read_text(encoding="utf-8"))
                        if isinstance(raw, Mapping) and raw.get("module_id") == safe:
                            return adv_path, "showcase"
                    except Exception:
                        continue
        return None

    def load_adventure_spec(
        self,
        module_id: str,
        *,
        ruleset: RulesetSchema | None = None,
    ) -> AdventureModuleSpec:
        """Load an AdventureModuleSpec by module_id (supports 'sandbox:<ruleset_id>')."""
        if module_id.startswith("sandbox:"):
            rs_id = module_id.removeprefix("sandbox:").strip()
            target_rs = ruleset if ruleset is not None else self.store.load_ruleset(rs_id)[0]
            return build_neutral_sandbox_adventure(target_rs)
        if module_id == "sandbox" and ruleset is not None:
            return build_neutral_sandbox_adventure(ruleset)
        found = self._find_adventure_path(module_id)
        if found is None:
            raise FileNotFoundError(f"Unknown adventure module '{module_id}'.")
        adv_path, _source = found
        return AdventureModuleSpec.model_validate_json(adv_path.read_text(encoding="utf-8"))

    def get_adventure(
        self,
        module_id: str | None = None,
        *,
        from_active_session: bool = False,
    ) -> dict[str, object]:
        """Return an adventure module JSON payload alongside source & lint report."""
        if from_active_session:
            if self.store.active_engine is None:
                raise ValueError("No active session is currently running.")
            adv = self.store.active_engine.adventure
            raw = adv.model_dump(mode="json")
            return {
                "adventure": raw,
                "source": "active_session",
                "path": "",
                "lint": self.lint_adventure(raw),
            }
        if not module_id or not module_id.strip():
            raise ValueError("get_adventure requires 'module_id' or from_active_session=True.")
        clean_id = module_id.strip()
        if clean_id.startswith("sandbox:"):
            adv = self.load_adventure_spec(clean_id)
            raw = adv.model_dump(mode="json")
            return {
                "adventure": raw,
                "source": "sandbox",
                "path": "",
                "lint": self.lint_adventure(raw),
            }
        found = self._find_adventure_path(clean_id)
        if found is None:
            raise FileNotFoundError(f"Unknown adventure module '{clean_id}'.")
        adv_path, source = found
        adv = AdventureModuleSpec.model_validate_json(adv_path.read_text(encoding="utf-8"))
        raw = adv.model_dump(mode="json")
        return {
            "adventure": raw,
            "source": source,
            "path": str(adv_path),
            "lint": self.lint_adventure(raw),
        }

    def get_ruleset_context(
        self,
        ruleset_id: str,
        *,
        compendium_query: str = "",
        category: str | None = None,
        limit: int = 30,
    ) -> dict[str, object]:
        """Expose ruleset actions/tiers/pools/archetypes & FTS5 compendium entries for authoring."""
        ruleset, rs_path = self.store.load_ruleset(ruleset_id)
        archetypes: list[dict[str, str]] = []
        cr_candidates = [
            rs_path.parent / "creation.json",
            rs_path.parent / ruleset.manifest.package_id / "creation.json",
        ]
        if self.store.sample_rulesets_dir is not None:
            cr_candidates.append(
                self.store.sample_rulesets_dir
                / "showcase"
                / ruleset.manifest.package_id
                / "creation.json"
            )
        for cr_path in cr_candidates:
            if cr_path.is_file():
                try:
                    cr = CreationGraphSpec.model_validate_json(cr_path.read_text(encoding="utf-8"))
                    for step in cr.steps:
                        if step.kind == "package_pick":
                            for opt in step.options:
                                archetypes.append(
                                    {
                                        "step_id": step.step_id,
                                        "option_id": opt.option_id,
                                        "label": opt.label,
                                    }
                                )
                    break
                except Exception:
                    continue

        comp_candidates = [
            self.store.rulesets_dir / f"{ruleset.manifest.package_id}.compendium.json",
            rs_path.parent / "compendium.json",
            rs_path.parent / ruleset.manifest.package_id / "compendium.json",
        ]
        if self.store.sample_rulesets_dir is not None:
            comp_candidates.append(
                self.store.sample_rulesets_dir
                / "showcase"
                / ruleset.manifest.package_id
                / "compendium.json"
            )
        comp_entries: list[CompendiumEntry] = []
        for cp in comp_candidates:
            if cp.is_file():
                try:
                    raw_list = json.loads(cp.read_text(encoding="utf-8"))
                    if isinstance(raw_list, list):
                        for item in raw_list:
                            try:
                                comp_entries.append(CompendiumEntry.model_validate(item))
                            except Exception:
                                continue
                    if comp_entries:
                        break
                except Exception:
                    continue

        valid_categories: set[str] = {
            "action",
            "condition",
            "form",
            "creature",
            "item",
            "table",
            "rule_note",
        }
        cat_filter: CompendiumCategory | None = (
            cast(CompendiumCategory, category)
            if category and category in valid_categories
            else None
        )
        matched_comp: list[dict[str, object]] = []
        safe_limit = max(1, min(100, int(limit)))
        if comp_entries:
            q = compendium_query.strip()
            if q:
                idx = CompendiumIndex(":memory:")
                try:
                    idx.upsert_entries(comp_entries)
                    hits = idx.search(q, category=cat_filter, limit=safe_limit)
                    matched_comp = [
                        {
                            "entry_id": h.entry.entry_id,
                            "name": h.entry.title,
                            "category": h.entry.category,
                            "summary": h.entry.body,
                            "structured_data": dict(h.entry.structured_fields),
                        }
                        for h in hits
                    ]
                finally:
                    idx.close()
            else:
                filtered = [e for e in comp_entries if not cat_filter or e.category == cat_filter]
                matched_comp = [
                    {
                        "entry_id": e.entry_id,
                        "name": e.title,
                        "category": e.category,
                        "summary": e.body,
                        "structured_data": dict(e.structured_fields),
                    }
                    for e in filtered[:safe_limit]
                ]

        actions_payload: list[dict[str, object]] = []
        for aid, act in sorted(ruleset.actions.items()):
            tier_ids: list[str] = []
            if act.resolution_id and act.resolution_id in ruleset.resolutions:
                tier_ids = [t.tier_id for t in ruleset.resolutions[act.resolution_id].tiers]
            actions_payload.append(
                {
                    "action_id": aid,
                    "label": act.label,
                    "category": act.category,
                    "resolution_id": act.resolution_id,
                    "tiers": tier_ids,
                }
            )

        return {
            "ruleset_id": ruleset.manifest.package_id,
            "ruleset_name": ruleset.manifest.name,
            "actions": actions_payload,
            "resource_pools": [
                {"pool_id": pid, "label": p.label}
                for pid, p in sorted(ruleset.resource_pools.items())
            ],
            "conditions": [
                {"condition_id": cid, "label": c.label}
                for cid, c in sorted(ruleset.conditions.items())
            ],
            "archetypes": archetypes,
            "compendium_entries": matched_comp,
        }

    def lint_adventure(self, raw_adventure: Mapping[str, object]) -> dict[str, object]:
        """Run zero-AI consistency, reachability, soft-lock, ruleset-ref & 3-Clue linting."""
        diagnostics: list[dict[str, str]] = []
        try:
            adv = AdventureModuleSpec.model_validate(raw_adventure)
        except Exception as exc:
            return {
                "valid": False,
                "diagnostics": [
                    {
                        "severity": "error",
                        "code": "SCHEMA_ERROR",
                        "target": "adventure",
                        "message": str(exc),
                    }
                ],
                "summary": {
                    "rooms": 0,
                    "reachable_rooms": 0,
                    "npcs": 0,
                    "items": 0,
                    "revelations": 0,
                },
            }

        ruleset: RulesetSchema | None = None
        try:
            ruleset, _ = self.store.load_ruleset(adv.ruleset_id)
        except Exception:
            diagnostics.append(
                {
                    "severity": "warning",
                    "code": "RULESET_MISSING",
                    "target": adv.ruleset_id,
                    "message": (
                        f"Target ruleset '{adv.ruleset_id}' is not installed in this library."
                    ),
                }
            )

        rooms_by_id = {r.room_id: r for r in adv.rooms}
        items_by_id = {it.item_id: it for it in adv.items}
        npcs_by_id = {n.entity_id: n for n in adv.npcs}
        props_by_id = {p.prop_id: p for r in adv.rooms for p in r.props}

        # 1. Start room & exit integrity + BFS reachability
        reachable: set[str] = set()
        if adv.start_room_id not in rooms_by_id:
            diagnostics.append(
                {
                    "severity": "error",
                    "code": "MISSING_START_ROOM",
                    "target": adv.start_room_id,
                    "message": f"start_room_id '{adv.start_room_id}' does not exist in rooms.",
                }
            )
        else:
            q: deque[str] = deque([adv.start_room_id])
            reachable.add(adv.start_room_id)
            while q:
                cur = q.popleft()
                for dir_name, dest in rooms_by_id[cur].exits.items():
                    if dest not in rooms_by_id:
                        diagnostics.append(
                            {
                                "severity": "error",
                                "code": "BROKEN_EXIT",
                                "target": f"{cur}:{dir_name}",
                                "message": (
                                    f"Exit '{dir_name}' in '{cur}' targets unknown room '{dest}'."
                                ),
                            }
                        )
                        continue
                    if dest not in reachable:
                        reachable.add(dest)
                        q.append(dest)
            for rid in sorted(rooms_by_id):
                if rid not in reachable:
                    diagnostics.append(
                        {
                            "severity": "warning",
                            "code": "UNREACHABLE_ROOM",
                            "target": rid,
                            "message": f"Room '{rid}' is not reachable from '{adv.start_room_id}'.",
                        }
                    )

        # Build item source room map for soft-lock checks
        item_sources: dict[str, set[str]] = {}
        for iid in adv.starter_item_ids:
            item_sources.setdefault(iid, set()).add("__starter__")
        for it in adv.items:
            if it.room_id:
                item_sources.setdefault(it.item_id, set()).add(it.room_id)
        for r in adv.rooms:
            for p in r.props:
                if p.reveals_item_id:
                    item_sources.setdefault(p.reveals_item_id, set()).add(r.room_id)
        for npc in adv.npcs:
            for cid in npc.carried_item_ids:
                item_sources.setdefault(cid, set()).add(npc.room_id)
            for topic in npc.topics:
                if topic.gives_item_id:
                    item_sources.setdefault(topic.gives_item_id, set()).add(npc.room_id)

        # 2. Key/Lock soft-lock reachability check
        if adv.start_room_id in rooms_by_id:
            for r in adv.rooms:
                for dir_name, gate in r.exit_gates.items():
                    key_id = gate.required_item_id
                    if not key_id:
                        continue
                    if key_id not in items_by_id:
                        diagnostics.append(
                            {
                                "severity": "error",
                                "code": "UNKNOWN_GATE_KEY",
                                "target": f"{r.room_id}:{dir_name}",
                                "message": f"Gate '{dir_name}' requires unknown item '{key_id}'.",
                            }
                        )
                        continue
                    # BFS avoiding this specific gated edge
                    free_rooms: set[str] = {adv.start_room_id}
                    bfs: deque[str] = deque([adv.start_room_id])
                    while bfs:
                        cur = bfs.popleft()
                        for ex_dir, dest in rooms_by_id[cur].exits.items():
                            if cur == r.room_id and ex_dir == dir_name:
                                continue
                            if dest in rooms_by_id and dest not in free_rooms:
                                free_rooms.add(dest)
                                bfs.append(dest)
                    srcs = item_sources.get(key_id, set())
                    if not srcs or ("__starter__" not in srcs and not (srcs & free_rooms)):
                        diagnostics.append(
                            {
                                "severity": "error",
                                "code": "LOCK_SOFT_LOCK",
                                "target": f"{r.room_id}:{dir_name}",
                                "message": (
                                    f"Key '{key_id}' for gate '{r.room_id}:{dir_name}' "
                                    "is unreachable without passing through that gate."
                                ),
                            }
                        )

        # 3. Item & ruleset reference validation
        for iid in adv.starter_item_ids:
            if iid not in items_by_id:
                diagnostics.append(
                    {
                        "severity": "error",
                        "code": "UNKNOWN_ITEM_REF",
                        "target": f"starter:{iid}",
                        "message": f"Starter item '{iid}' is missing from adventure items.",
                    }
                )
        for slot_entry in adv.pc_loadout:
            liid = slot_entry.get("item_id")
            if isinstance(liid, str) and liid and liid not in items_by_id:
                diagnostics.append(
                    {
                        "severity": "error",
                        "code": "UNKNOWN_ITEM_REF",
                        "target": f"pc_loadout:{liid}",
                        "message": f"Loadout item '{liid}' is missing from adventure items.",
                    }
                )
        for r in adv.rooms:
            if r.vtt_map is not None:
                try:
                    SpatialSceneMap.model_validate(r.vtt_map)
                except Exception as exc:
                    diagnostics.append(
                        {
                            "severity": "error",
                            "code": "INVALID_VTT_MAP",
                            "target": f"room:{r.room_id}",
                            "message": f"Room '{r.room_id}' has invalid vtt_map: {exc}",
                        }
                    )
            if (
                ruleset is not None
                and r.entry_hazard_action_id
                and r.entry_hazard_action_id not in ruleset.actions
            ):
                diagnostics.append(
                    {
                        "severity": "error",
                        "code": "UNKNOWN_ACTION_REF",
                        "target": r.room_id,
                        "message": (
                            f"Room '{r.room_id}' entry_hazard_action_id "
                            f"'{r.entry_hazard_action_id}' missing from ruleset."
                        ),
                    }
                )
            for p in r.props:
                if p.reveals_item_id and p.reveals_item_id not in items_by_id:
                    diagnostics.append(
                        {
                            "severity": "error",
                            "code": "UNKNOWN_ITEM_REF",
                            "target": f"prop:{p.prop_id}",
                            "message": (
                                f"Prop '{p.prop_id}' reveals unknown item '{p.reveals_item_id}'."
                            ),
                        }
                    )
                if p.required_item_id and p.required_item_id not in items_by_id:
                    diagnostics.append(
                        {
                            "severity": "error",
                            "code": "UNKNOWN_ITEM_REF",
                            "target": f"prop:{p.prop_id}",
                            "message": (
                                f"Prop '{p.prop_id}' requires unknown item '{p.required_item_id}'."
                            ),
                        }
                    )
                if ruleset is not None and p.check_action_id:
                    act = ruleset.actions.get(p.check_action_id)
                    if act is None:
                        diagnostics.append(
                            {
                                "severity": "error",
                                "code": "UNKNOWN_ACTION_REF",
                                "target": f"prop:{p.prop_id}",
                                "message": (
                                    f"Prop '{p.prop_id}' check_action_id "
                                    f"'{p.check_action_id}' missing from ruleset."
                                ),
                            }
                        )
                    elif p.success_tier_ids and act.resolution_id in ruleset.resolutions:
                        valid_tiers = {
                            t.tier_id for t in ruleset.resolutions[act.resolution_id].tiers
                        }
                        for tid in p.success_tier_ids:
                            if tid not in valid_tiers:
                                diagnostics.append(
                                    {
                                        "severity": "error",
                                        "code": "UNKNOWN_TIER_REF",
                                        "target": f"prop:{p.prop_id}",
                                        "message": (
                                            f"Prop '{p.prop_id}' tier '{tid}' not in "
                                            f"resolution '{act.resolution_id}'."
                                        ),
                                    }
                                )

        if (
            ruleset is not None
            and adv.defeat_pool_id
            and adv.defeat_pool_id not in ruleset.resource_pools
        ):
            diagnostics.append(
                {
                    "severity": "error",
                    "code": "UNKNOWN_POOL_REF",
                    "target": "adventure",
                    "message": f"defeat_pool_id '{adv.defeat_pool_id}' missing from ruleset.",
                }
            )

        for npc in adv.npcs:
            if npc.room_id not in rooms_by_id:
                diagnostics.append(
                    {
                        "severity": "error",
                        "code": "UNKNOWN_ROOM_REF",
                        "target": f"npc:{npc.entity_id}",
                        "message": (
                            f"NPC '{npc.entity_id}' references unknown room '{npc.room_id}'."
                        ),
                    }
                )
            if ruleset is not None:
                for label, aid in (
                    ("counter_action_id", npc.counter_action_id),
                    ("combat_action_id", npc.combat_action_id),
                ):
                    if aid and aid not in ruleset.actions:
                        diagnostics.append(
                            {
                                "severity": "error",
                                "code": "UNKNOWN_ACTION_REF",
                                "target": f"npc:{npc.entity_id}",
                                "message": (
                                    f"NPC '{npc.entity_id}' {label} '{aid}' missing from ruleset."
                                ),
                            }
                        )
            for topic in npc.topics:
                if topic.gives_item_id and topic.gives_item_id not in items_by_id:
                    diagnostics.append(
                        {
                            "severity": "error",
                            "code": "UNKNOWN_ITEM_REF",
                            "target": f"npc:{npc.entity_id}:{topic.topic_id}",
                            "message": (
                                f"Dialogue topic '{topic.topic_id}' gives unknown item "
                                f"'{topic.gives_item_id}'."
                            ),
                        }
                    )

        # 4. 3-Clue Matrix check
        revelation_count = 0
        if adv.clue_matrix:
            try:
                matrix = MysteryClueMatrix.model_validate(adv.clue_matrix)
                revelation_count = len(matrix.revelations)
                for rev_id, rev in sorted(matrix.revelations.items()):
                    if len(rev.clue_sources) < 3:
                        diagnostics.append(
                            {
                                "severity": "warning",
                                "code": "CLUE_BOTTLENECK",
                                "target": rev_id,
                                "message": (
                                    f"Revelation '{rev.title}' has {len(rev.clue_sources)}/3 "
                                    "clue sources (recommend >= 3)."
                                ),
                            }
                        )
                    for src in rev.clue_sources:
                        tid = src.target_id
                        if not tid:
                            continue
                        if src.kind == "room_prop" and tid not in props_by_id:
                            diagnostics.append(
                                {
                                    "severity": "warning",
                                    "code": "CLUE_TARGET_MISSING",
                                    "target": f"{rev_id}:{src.source_id}",
                                    "message": f"Clue source references unknown prop '{tid}'.",
                                }
                            )
                        elif src.kind == "item" and tid not in items_by_id:
                            diagnostics.append(
                                {
                                    "severity": "warning",
                                    "code": "CLUE_TARGET_MISSING",
                                    "target": f"{rev_id}:{src.source_id}",
                                    "message": f"Clue source references unknown item '{tid}'.",
                                }
                            )
                        elif src.kind == "npc_dialogue" and tid not in npcs_by_id:
                            diagnostics.append(
                                {
                                    "severity": "warning",
                                    "code": "CLUE_TARGET_MISSING",
                                    "target": f"{rev_id}:{src.source_id}",
                                    "message": f"Clue source references unknown NPC '{tid}'.",
                                }
                            )
            except Exception as exc:
                diagnostics.append(
                    {
                        "severity": "error",
                        "code": "CLUE_MATRIX_INVALID",
                        "target": "clue_matrix",
                        "message": str(exc),
                    }
                )

        # 5. Quest Graph lint
        if adv.quest_graphs:
            qg_map: dict[str, QuestGraph] = {}
            for raw_qg in adv.quest_graphs:
                try:
                    qg = QuestGraph.model_validate(raw_qg)
                    qg_map[qg.quest_id] = qg
                except Exception as exc:
                    diagnostics.append(
                        {
                            "severity": "error",
                            "code": "QUEST_GRAPH_INVALID",
                            "target": "quest_graphs",
                            "message": str(exc),
                        }
                    )
            if qg_map:
                for issue in lint_quest_graphs(qg_map, known_node_ids=list(rooms_by_id)):
                    diagnostics.append(
                        {
                            "severity": issue.severity,
                            "code": issue.code,
                            "target": issue.revelation_id,
                            "message": issue.message,
                        }
                    )

        has_error = any(d["severity"] == "error" for d in diagnostics)
        return {
            "valid": not has_error,
            "diagnostics": diagnostics,
            "summary": {
                "rooms": len(adv.rooms),
                "reachable_rooms": len(reachable),
                "npcs": len(adv.npcs),
                "items": len(adv.items),
                "revelations": revelation_count,
            },
        }

    def save_adventure(
        self,
        raw_adventure: Mapping[str, object],
        *,
        apply_to_active_session: bool = False,
    ) -> dict[str, object]:
        """Validate and persist an adventure module to `<data_dir>/adventures/`."""
        adv = AdventureModuleSpec.model_validate(raw_adventure)
        safe_id = _safe_module_id(adv.module_id)
        out_path = self._adventures_dir() / f"{safe_id}.adventure.json"
        payload = adv.model_dump(mode="json")
        out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        lint = self.lint_adventure(payload)
        applied = False

        if apply_to_active_session and self.store.active_engine is not None:
            eng = self.store.active_engine
            eng.adventure = adv
            eng.rooms = {r.room_id: r for r in adv.rooms}
            eng._npc_specs = {n.entity_id: n for n in adv.npcs}
            eng._item_specs = {it.item_id: it for it in adv.items}
            rt = self.store.active_runtime
            if rt is not None:
                for raw_lang in adv.languages:
                    try:
                        lb = LanguageBlock.model_validate(raw_lang)
                        rt.languages[lb.language_id] = lb
                    except Exception:
                        continue
                for raw_chan in adv.comms_channels:
                    try:
                        cp = ChannelPreset.model_validate(raw_chan)
                        rt.channel_registry = rt.channel_registry.save_preset(cp)
                    except Exception:
                        continue
                rt._sync_room_maps_with_engine()
                cdir = rt.campaign_dir
                (cdir / "adventure.json").write_text(
                    json.dumps(payload, indent=2) + "\n", encoding="utf-8"
                )
            self.store._persist_active_engine()
            applied = True

        return {
            "module_id": safe_id,
            "path": str(out_path),
            "lint": lint,
            "applied_to_active_session": applied,
        }

    def delete_adventure(self, module_id: str) -> dict[str, object]:
        """Delete a user-authored adventure module (never touches bundled showcase files)."""
        safe_id = _safe_module_id(module_id)
        target = self._adventures_dir() / f"{safe_id}.adventure.json"
        if not target.is_file():
            raise FileNotFoundError(f"User adventure module '{safe_id}' not found.")
        target.unlink()
        return {"deleted": safe_id}

    def export_adventure(self, module_id: str, output_path: Path) -> dict[str, object]:
        """Export a validated adventure module JSON to output_path."""
        adv = self.load_adventure_spec(module_id)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(adv.model_dump_json(indent=2) + "\n", encoding="utf-8")
        return {"module_id": adv.module_id, "output_path": str(output_path)}

    def import_adventure(
        self,
        source_path: Path,
        *,
        module_id_override: str | None = None,
    ) -> dict[str, object]:
        """Import and validate an adventure JSON file into user adventures directory."""
        if not source_path.is_file():
            raise FileNotFoundError(f"Adventure JSON file not found: {source_path}")
        raw = json.loads(source_path.read_text(encoding="utf-8"))
        if not isinstance(raw, Mapping):
            raise ValueError("Adventure JSON must be an object.")
        merged = dict(cast(Mapping[str, object], raw))
        if module_id_override and module_id_override.strip():
            merged["module_id"] = _safe_module_id(module_id_override)
        return self.save_adventure(merged, apply_to_active_session=False)

    def estimate_module_encounter_threat(
        self,
        ruleset_id: str,
        adversary_specs: Sequence[Mapping[str, object]],
        *,
        party_size: int = 2,
    ) -> dict[str, object]:
        """Estimate encounter threat tier pre-game or against the live active party."""
        ruleset, _ = self.store.load_ruleset(ruleset_id)
        party: list[EntityState] = []
        if (
            self.store.active_engine is not None
            and self.store.active_engine.ruleset.manifest.package_id == ruleset.manifest.package_id
        ):
            party = [
                ent
                for ent in self.store.active_engine.state.entities.values()
                if ent.is_player_controlled
            ]
        if not party:
            base_pools: dict[str, int] = {}
            for pid, pdef in ruleset.resource_pools.items():
                if isinstance(pdef.default_current, int) and not isinstance(
                    pdef.default_current, bool
                ):
                    base_pools[pid] = max(1, pdef.default_current)
            count = max(1, min(8, int(party_size)))
            party = [
                EntityState(
                    entity_id=f"pc_sim_{i + 1}",
                    name=f"Hero {i + 1}",
                    pools=dict(base_pools),
                    is_player_controlled=True,
                )
                for i in range(count)
            ]
        result: dict[str, Any] = estimate_encounter_threat(ruleset, party, adversary_specs)
        return result
