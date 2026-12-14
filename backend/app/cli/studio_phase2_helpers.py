"""Modular Phase 2 IDE helpers: Dependency Graph, Atomic Rename, Examples & Compendium CSV/MD."""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Mapping, Sequence
from typing import Literal

from app.ingestion import (
    CompendiumCategory,
    CompendiumEntry,
    SourceCitation,
    canonical_sha256,
    lint_ruleset_schema,
)
from app.ruleset_vm import RulesetSchema

_REF_PATTERN = re.compile(r"@(self|target)\.([A-Za-z_][A-Za-z0-9_]*)")


def _extract_refs(expr: str | None) -> list[str]:
    if not expr:
        return []
    return [m.group(2) for m in _REF_PATTERN.finditer(expr)]


def _rewrite_formula_ref(expr: str | None, old_id: str, new_id: str) -> str | None:
    if expr is None:
        return None
    pattern = re.compile(rf"(@(?:self|target)\.){re.escape(old_id)}\b")
    return pattern.sub(rf"\g<1>{new_id}", expr)


def analyze_ruleset_dependencies(ruleset: RulesetSchema) -> dict[str, object]:
    """Build dependency nodes, formula/mechanic edges & §1.0 module readiness diagnostics."""
    nodes: list[dict[str, str]] = []
    edges: list[dict[str, str]] = []
    prop_ids = set(ruleset.properties) | set(ruleset.resource_pools)

    for pid, prop in sorted(ruleset.properties.items()):
        nodes.append({"id": f"property:{pid}", "kind": "property", "label": prop.label})
        for ref in _extract_refs(prop.formula):
            tgt_kind = "resource_pool" if ref in ruleset.resource_pools else "property"
            if ref in prop_ids:
                edges.append(
                    {"from": f"property:{pid}", "to": f"{tgt_kind}:{ref}", "relation": "formula"}
                )

    for pool_id, pool in sorted(ruleset.resource_pools.items()):
        nodes.append(
            {"id": f"resource_pool:{pool_id}", "kind": "resource_pool", "label": pool.label}
        )
        for ref in _extract_refs(pool.max_formula):
            if ref in prop_ids:
                edges.append(
                    {
                        "from": f"resource_pool:{pool_id}",
                        "to": f"property:{ref}",
                        "relation": "max_formula",
                    }
                )

    for rid, res in sorted(ruleset.resolutions.items()):
        nodes.append({"id": f"resolution:{rid}", "kind": "resolution", "label": res.label})
        for expr, rel in (
            (res.modifier_formula, "modifier"),
            (res.target_formula, "target"),
        ):
            for ref in _extract_refs(expr):
                if ref in ruleset.properties:
                    edges.append(
                        {"from": f"resolution:{rid}", "to": f"property:{ref}", "relation": rel}
                    )
        for tier in res.tiers:
            for ref in _extract_refs(tier.condition):
                if ref in ruleset.properties:
                    edges.append(
                        {
                            "from": f"resolution:{rid}",
                            "to": f"property:{ref}",
                            "relation": "tier_condition",
                        }
                    )
            for eff in tier.effects:
                if eff.kind in {"add_condition", "remove_condition"} and eff.target_key:
                    edges.append(
                        {
                            "from": f"resolution:{rid}",
                            "to": f"condition:{eff.target_key}",
                            "relation": eff.kind,
                        }
                    )

    for aid, act in sorted(ruleset.actions.items()):
        nodes.append({"id": f"action:{aid}", "kind": "action", "label": act.label})
        if act.resolution_id:
            edges.append(
                {
                    "from": f"action:{aid}",
                    "to": f"resolution:{act.resolution_id}",
                    "relation": "uses_resolution",
                }
            )
        for ref in _extract_refs(act.requires):
            if ref in ruleset.properties:
                edges.append(
                    {"from": f"action:{aid}", "to": f"property:{ref}", "relation": "requires"}
                )
        for pool_id, cost_expr in sorted(act.pool_costs.items()):
            edges.append(
                {
                    "from": f"action:{aid}",
                    "to": f"resource_pool:{pool_id}",
                    "relation": "spends_pool",
                }
            )
            for ref in _extract_refs(cost_expr):
                if ref in ruleset.properties:
                    edges.append(
                        {"from": f"action:{aid}", "to": f"property:{ref}", "relation": "cost_ref"}
                    )

    for cid, cond in sorted(ruleset.conditions.items()):
        nodes.append({"id": f"condition:{cid}", "kind": "condition", "label": cond.label})

    for fid, form in sorted(ruleset.forms.items()):
        nodes.append({"id": f"form:{fid}", "kind": "form", "label": form.label})

    lint_report = lint_ruleset_schema(ruleset)
    return {
        "nodes": nodes,
        "edges": edges,
        "module_readiness": [m.model_dump(mode="json") for m in lint_report.module_readiness],
        "is_valid": lint_report.is_valid,
        "diagnostics": [d.model_dump(mode="json") for d in lint_report.diagnostics],
    }


def rename_ruleset_property(
    ruleset: RulesetSchema,
    old_id: str,
    new_id: str,
) -> RulesetSchema:
    """Atomically rename a property and rewrite all `@self.<old>` / `@target.<old>` AST refs."""
    old_clean = old_id.strip()
    new_clean = new_id.strip()
    if old_clean not in ruleset.properties:
        raise KeyError(f"Unknown property '{old_clean}'.")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", new_clean):
        raise ValueError(f"Invalid identifier '{new_clean}'.")
    if old_clean == new_clean:
        return ruleset
    if new_clean in ruleset.properties or new_clean in ruleset.resource_pools:
        raise ValueError(f"Target property id '{new_clean}' already exists.")

    def _rw_eff(eff: object) -> object:
        # EffectSpec has optional formula string
        formula = getattr(eff, "formula", None)
        model_copy = getattr(eff, "model_copy", None)
        if callable(model_copy) and isinstance(formula, str):
            return model_copy(
                update={"formula": _rewrite_formula_ref(formula, old_clean, new_clean)}
            )
        return eff

    new_props: dict[str, object] = {}
    for pid, prop in ruleset.properties.items():
        rw_formula = _rewrite_formula_ref(prop.formula, old_clean, new_clean)
        if pid == old_clean:
            new_props[new_clean] = prop.model_copy(
                update={"prop_id": new_clean, "formula": rw_formula}
            )
        else:
            new_props[pid] = (
                prop.model_copy(update={"formula": rw_formula})
                if rw_formula != prop.formula
                else prop
            )

    new_pools = {
        k: pool.model_copy(
            update={"max_formula": _rewrite_formula_ref(pool.max_formula, old_clean, new_clean)}
        )
        for k, pool in ruleset.resource_pools.items()
    }

    new_res = {}
    for rid, res in ruleset.resolutions.items():
        new_tiers = tuple(
            tier.model_copy(
                update={
                    "condition": _rewrite_formula_ref(tier.condition, old_clean, new_clean)
                    or tier.condition,
                    "effects": tuple(_rw_eff(e) for e in tier.effects),
                }
            )
            for tier in res.tiers
        )
        new_res[rid] = res.model_copy(
            update={
                "modifier_formula": _rewrite_formula_ref(res.modifier_formula, old_clean, new_clean)
                or res.modifier_formula,
                "target_formula": _rewrite_formula_ref(res.target_formula, old_clean, new_clean),
                "tiers": new_tiers,
            }
        )

    new_actions = {}
    for aid, act in ruleset.actions.items():
        new_costs = {
            ck: _rewrite_formula_ref(cv, old_clean, new_clean) or cv
            for ck, cv in act.pool_costs.items()
        }
        new_actions[aid] = act.model_copy(
            update={
                "requires": _rewrite_formula_ref(act.requires, old_clean, new_clean)
                or act.requires,
                "pool_costs": new_costs,
                "default_effects": tuple(_rw_eff(e) for e in act.default_effects),
            }
        )

    new_hooks = {
        hk: hook.model_copy(
            update={
                "condition": _rewrite_formula_ref(hook.condition, old_clean, new_clean)
                or hook.condition,
                "effects": tuple(_rw_eff(e) for e in hook.effects),
            }
        )
        for hk, hook in ruleset.event_hooks.items()
    }

    new_conds = {}
    for cid, cond in ruleset.conditions.items():
        mods = {
            (new_clean if mk == old_clean else mk): (
                _rewrite_formula_ref(mv, old_clean, new_clean) or mv
            )
            for mk, mv in cond.property_modifiers.items()
        }
        new_conds[cid] = cond.model_copy(update={"property_modifiers": mods})

    new_forms = {}
    for fid, form in ruleset.forms.items():
        vals = {
            (new_clean if fk == old_clean else fk): fv for fk, fv in form.property_values.items()
        }
        deltas = {
            (new_clean if dk == old_clean else dk): (
                _rewrite_formula_ref(dv, old_clean, new_clean) or dv
            )
            for dk, dv in form.property_deltas.items()
        }
        new_forms[fid] = form.model_copy(
            update={"property_values": vals, "property_deltas": deltas}
        )

    updated = ruleset.model_copy(
        update={
            "properties": new_props,
            "resource_pools": new_pools,
            "resolutions": new_res,
            "actions": new_actions,
            "event_hooks": new_hooks,
            "conditions": new_conds,
            "forms": new_forms,
        }
    )
    errs = updated.validate_graph()
    if errs:
        raise ValueError("; ".join(errs))
    return updated


def list_paradigm_example_templates() -> list[dict[str, object]]:
    """Return 7 agnostic example ruleset snippets covering core resolution paradigms."""
    return [
        {
            "example_id": "roll_over",
            "title": "Roll-Over Target Number (Tactical)",
            "paradigm": "roll_over",
            "formula_example": "@self.might + 2",
            "wizard_config": {
                "package_id": "example_roll_over",
                "name": "Example Tactical Roll-Over",
                "paradigm": "roll_over",
                "flow_mode": "round_initiative",
                "creation_paradigm": "point_buy",
            },
        },
        {
            "example_id": "roll_under",
            "title": "Percentile Roll-Under (Investigative)",
            "paradigm": "roll_under",
            "formula_example": "@self.cognition * 5",
            "wizard_config": {
                "package_id": "example_roll_under",
                "name": "Example Percentile Roll-Under",
                "paradigm": "roll_under",
                "flow_mode": "freeform",
                "creation_paradigm": "lifepath",
            },
        },
        {
            "example_id": "tiered_2d6",
            "title": "Tiered 2d6 + Clocks (Narrative)",
            "paradigm": "tiered_2d6",
            "formula_example": "@self.finesse",
            "wizard_config": {
                "package_id": "example_tiered_2d6",
                "name": "Example Tiered 2d6",
                "paradigm": "tiered_2d6",
                "flow_mode": "popcorn_spotlight",
                "creation_paradigm": "package_pick",
            },
        },
        {
            "example_id": "dice_pool",
            "title": "Success-Counting Dice Pool",
            "paradigm": "dice_pool",
            "formula_example": "@self.agility + 2",
            "wizard_config": {
                "package_id": "example_dice_pool",
                "name": "Example Success Pool",
                "paradigm": "dice_pool",
                "flow_mode": "round_initiative",
                "creation_paradigm": "point_buy",
            },
        },
        {
            "example_id": "step_dice",
            "title": "Polyhedral Step-Die + Wild Die",
            "paradigm": "step_dice",
            "formula_example": "@self.resolve",
            "wizard_config": {
                "package_id": "example_step_dice",
                "name": "Example Step-Die",
                "paradigm": "step_dice",
                "flow_mode": "round_initiative",
                "creation_paradigm": "standard_array",
            },
        },
        {
            "example_id": "card_draw",
            "title": "Shared Fate Deck Draw",
            "paradigm": "card_draw",
            "formula_example": "@self.cognition",
            "wizard_config": {
                "package_id": "example_card_draw",
                "name": "Example Fate Deck",
                "paradigm": "card_draw",
                "flow_mode": "freeform",
                "creation_paradigm": "package_pick",
            },
        },
        {
            "example_id": "coin_flip",
            "title": "Binary Coin-Flip Fate Resolution",
            "paradigm": "coin_flip",
            "formula_example": "@self.resolve",
            "wizard_config": {
                "package_id": "example_coin_flip",
                "name": "Example Coin-Flip Fate",
                "paradigm": "coin_flip",
                "flow_mode": "freeform",
                "creation_paradigm": "random_roll",
            },
        },
    ]


def export_compendium_text(
    entries: Sequence[CompendiumEntry],
    fmt: Literal["csv", "markdown"],
) -> str:
    """Export CompendiumEntry records as spreadsheet-ready CSV or Markdown tables."""
    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["entry_id", "category", "title", "tags", "body"])
        for e in entries:
            writer.writerow([e.entry_id, e.category, e.title, "|".join(e.tags), e.body])
        return buf.getvalue()

    lines = [
        "| ID | Category | Title | Tags | Body |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]
    for e in entries:
        body_clean = e.body.replace("\n", " ").replace("|", "/")
        lines.append(
            f"| {e.entry_id} | {e.category} | {e.title} | {','.join(e.tags)} | {body_clean} |"
        )
    return "\n".join(lines) + "\n"


def import_compendium_text(
    content: str,
    fmt: Literal["csv", "markdown"],
    *,
    source_name: str,
    structured_defaults: Mapping[str, str] | None = None,
) -> list[CompendiumEntry]:
    """Parse CSV or Markdown table rows into validated CompendiumEntry records."""
    valid_cats = {"action", "item", "creature", "condition", "rule_note", "form", "table"}
    defaults = {str(k): str(v) for k, v in (structured_defaults or {}).items()}
    entries: list[CompendiumEntry] = []

    if fmt == "csv":
        reader = csv.DictReader(io.StringIO(content.strip()))
        for idx, row in enumerate(reader, start=1):
            title = str(row.get("title") or "").strip()
            if not title:
                continue
            eid = str(row.get("entry_id") or f"comp_csv_{idx}").strip()
            cat_raw = str(row.get("category") or "rule_note").strip()
            cat: CompendiumCategory = (
                cat_raw if cat_raw in valid_cats else "rule_note"  # type: ignore[assignment]
            )
            tags = tuple(t.strip() for t in str(row.get("tags") or "").split("|") if t.strip()) or (
                cat,
            )
            body = str(row.get("body") or title).strip()
            entries.append(
                CompendiumEntry(
                    entry_id=eid,
                    category=cat,
                    title=title,
                    body=body,
                    tags=tags,
                    structured_fields=defaults,
                    citation=SourceCitation(source_name=source_name, source_kind="csv"),
                    content_hash=canonical_sha256({"id": eid, "title": title, "body": body}),
                )
            )
    else:
        for line in content.splitlines():
            stripped = line.strip()
            if not stripped.startswith("|") or stripped.startswith("| ID "):
                continue
            if not stripped.replace("|", "").replace(":", "").replace("-", "").strip():
                continue
            cols = [c.strip() for c in stripped.strip("|").split("|")]
            if len(cols) >= 3:
                eid = cols[0] or f"comp_md_{len(entries) + 1}"
                cat_raw = cols[1] if cols[1] in valid_cats else "rule_note"
                cat = cat_raw  # type: ignore[assignment]
                title = cols[2] or eid
                tags = tuple(
                    t.strip() for t in (cols[3] if len(cols) > 3 else "").split(",") if t.strip()
                ) or (cat,)
                body = cols[4] if len(cols) > 4 and cols[4] else title
                entries.append(
                    CompendiumEntry(
                        entry_id=eid,
                        category=cat,
                        title=title,
                        body=body,
                        tags=tags,
                        structured_fields=defaults,
                        citation=SourceCitation(source_name=source_name, source_kind="markdown"),
                        content_hash=canonical_sha256({"id": eid, "title": title, "body": body}),
                    )
                )
    return entries


__all__ = [
    "analyze_ruleset_dependencies",
    "export_compendium_text",
    "import_compendium_text",
    "list_paradigm_example_templates",
    "rename_ruleset_property",
]
