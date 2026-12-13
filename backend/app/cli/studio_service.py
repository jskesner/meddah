"""Ruleset Ingestion, Staging Diff Workbench, Wizard, Formula & Balance Studio service."""

from __future__ import annotations

import base64
import dataclasses
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, cast

from app.ingestion import (
    CompendiumEntry,
    IngestionStagingJob,
    PoliteFetchPolicy,
    PoliteUrlIngestor,
    ProposalDecision,
    SourceKind,
    SubpageDiscoveryCandidate,
    SystemWizardConfig,
    analyze_resolution_probabilities,
    bulk_accept_proposals,
    commit_staging_job,
    create_staging_job_from_document,
    extract_markdown_compendium_entries,
    lint_ruleset_schema,
    parse_csv,
    parse_document_bytes,
    parse_html,
    parse_markdown,
    parse_text,
    preview_commit,
    review_proposal,
    run_deterministic_system_wizard,
    run_ruleset_schema_probes,
)
from app.ruleset_vm import (
    DeterministicRngStream,
    EntityState,
    RandomizerSpec,
    RulesetSchema,
    ScalarValue,
    compute_entity_view,
    evaluate_formula,
    explain_ast_deterministically,
    resolve_randomizer,
)

if TYPE_CHECKING:
    from app.cli.campaign_store import HeadlessLibraryStore


def _safe_pkg_id(raw_id: str) -> str:
    cleaned = raw_id.strip()
    if (
        not cleaned
        or "/" in cleaned
        or "\\" in cleaned
        or ".." in cleaned
        or cleaned.startswith(".")
    ):
        raise ValueError(f"Unsafe package_id: {raw_id!r}")
    return cleaned


def _infer_source_kind(filename: str) -> SourceKind:
    low = filename.strip().lower()
    if low.endswith((".md", ".markdown")):
        return "markdown"
    if low.endswith((".html", ".htm")):
        return "html"
    if low.endswith((".csv", ".tsv")):
        return "csv"
    if low.endswith(".pdf"):
        return "pdf"
    return "txt"


def _default_entity_ctx(ruleset: RulesetSchema) -> dict[str, object]:
    base_props: dict[str, ScalarValue] = {
        pid: prop.default_value for pid, prop in ruleset.properties.items() if prop.formula is None
    }
    pools: dict[str, int] = {
        pool_id: (
            pool.default_current
            if isinstance(pool.default_current, int) and not isinstance(pool.default_current, bool)
            else 0
        )
        for pool_id, pool in ruleset.resource_pools.items()
    }
    ent = EntityState(
        entity_id="sandbox_preview",
        name="Sandbox Actor",
        base_properties=base_props,
        pools=pools,
        is_player_controlled=True,
    )
    return compute_entity_view(ruleset, ent).to_eval_context()


class RulesetStudioService:
    """Backend orchestrator for Phase 1-2 Ruleset Ingestion, Authoring & Balance Studios."""

    def __init__(self, store: HeadlessLibraryStore) -> None:
        self.store = store
        self._staging_jobs: dict[str, IngestionStagingJob] = {}
        self._job_meta: dict[str, dict[str, str | None]] = {}
        self._staged_compendium: dict[str, tuple[CompendiumEntry, ...]] = {}

    def _resolve_existing(self, ruleset_id: str | None) -> RulesetSchema | None:
        if ruleset_id is None or not ruleset_id.strip():
            return None
        ruleset, _ = self.store.load_ruleset(ruleset_id.strip())
        return ruleset

    def get_ruleset(self, ruleset_id_or_path: str) -> dict[str, object]:
        """Load one ruleset plus graph errors, static linter diagnostics & 14 probes."""
        ruleset, path = self.store.load_ruleset(ruleset_id_or_path)
        graph_errors = ruleset.validate_graph()
        lint_report = lint_ruleset_schema(ruleset)
        probes = run_ruleset_schema_probes(ruleset)
        return {
            "ruleset": ruleset.model_dump(mode="json"),
            "ruleset_hash": ruleset.content_hash(),
            "path": str(path),
            "graph_errors": list(graph_errors),
            "lint_report": lint_report.model_dump(mode="json"),
            "probes": [p.model_dump(mode="json") for p in probes],
        }

    def save_ruleset(self, ruleset_data: Mapping[str, object]) -> dict[str, object]:
        """Validate, lint, and persist a RulesetSchema JSON file into library rulesets_dir."""
        ruleset = RulesetSchema.model_validate(dict(ruleset_data))
        graph_errors = ruleset.validate_graph()
        if graph_errors:
            raise ValueError("; ".join(graph_errors))
        lint_report = lint_ruleset_schema(ruleset)
        pkg_id = _safe_pkg_id(ruleset.manifest.package_id)
        self.store.rulesets_dir.mkdir(parents=True, exist_ok=True)
        dest = self.store.rulesets_dir / f"{pkg_id}.json"
        dest.write_text(ruleset.model_dump_json(indent=2), encoding="utf-8")
        return {
            "package_id": pkg_id,
            "name": ruleset.manifest.name,
            "ruleset_hash": ruleset.content_hash(),
            "path": str(dest),
            "lint_report": lint_report.model_dump(mode="json"),
            "ruleset": ruleset.model_dump(mode="json"),
        }

    def run_wizard(self, params: Mapping[str, object]) -> dict[str, object]:
        """Generate a valid RulesetSchema + CreationGraph via deterministic System Wizard."""
        payload = dict(params)
        save_to_library = bool(payload.pop("save_to_library", True))
        payload.pop("action", None)
        cfg = SystemWizardConfig.model_validate(payload)
        ruleset, creation_graph = run_deterministic_system_wizard(cfg)
        lint_report = lint_ruleset_schema(ruleset)

        dest_str: str | None = None
        if save_to_library:
            pkg_id = _safe_pkg_id(ruleset.manifest.package_id)
            self.store.rulesets_dir.mkdir(parents=True, exist_ok=True)
            dest = self.store.rulesets_dir / f"{pkg_id}.json"
            dest.write_text(ruleset.model_dump_json(indent=2), encoding="utf-8")
            dest_str = str(dest)

        return {
            "package_id": ruleset.manifest.package_id,
            "name": ruleset.manifest.name,
            "ruleset_hash": ruleset.content_hash(),
            "path": dest_str,
            "ruleset": ruleset.model_dump(mode="json"),
            "creation_graph": creation_graph.model_dump(mode="json"),
            "lint_report": lint_report.model_dump(mode="json"),
        }

    def ingest_document(self, params: Mapping[str, object]) -> dict[str, object]:
        """Parse an uploaded/pasted document, run 14 semantic probes & open a staging job."""
        filename = str(params.get("filename") or "uploaded.md").strip() or "uploaded.md"
        kind = _infer_source_kind(filename)
        content_b64 = params.get("content_base64")
        content_text = str(params.get("content_text") or "")

        if isinstance(content_b64, str) and content_b64.strip():
            raw_bytes = base64.b64decode(content_b64.strip())
            doc = parse_document_bytes(
                raw_bytes,
                source_name=filename,
                source_kind=kind,
                sandboxed=False,
            )
        elif kind == "markdown":
            doc = parse_markdown(content_text, source_name=filename)
        elif kind == "html":
            doc = parse_html(content_text, source_name=filename)
        elif kind == "csv":
            doc = parse_csv(content_text, source_name=filename)
        elif kind == "pdf":
            doc = parse_document_bytes(
                content_text.encode("utf-8"),
                source_name=filename,
                source_kind="pdf",
                sandboxed=False,
            )
        else:
            doc = parse_text(content_text, source_name=filename)

        target_rs_id = str(params["target_ruleset_id"]) if params.get("target_ruleset_id") else None
        existing = self._resolve_existing(target_rs_id)
        pkg_id = (
            str(params["package_id"]).strip()
            if params.get("package_id")
            else (
                existing.manifest.package_id
                if existing is not None
                else f"ingested_{Path(filename).stem.lower().replace('-', '_') or 'ruleset'}"
            )
        )
        safe_pkg = _safe_pkg_id(pkg_id)
        name = (
            str(params["name"]).strip()
            if params.get("name")
            else (existing.manifest.name if existing is not None else doc.title or filename)
        )

        job = create_staging_job_from_document(
            doc,
            existing_ruleset=existing,
            run_probes=True,
            package_id=safe_pkg,
            name=name,
        )
        comp_entries = tuple(extract_markdown_compendium_entries(doc))
        self._staging_jobs[job.job_id] = job
        self._job_meta[job.job_id] = {
            "target_ruleset_id": target_rs_id,
            "package_id": safe_pkg,
            "name": name,
        }
        self._staged_compendium[job.job_id] = comp_entries
        return {
            "job": job.model_dump(mode="json"),
            "sections_count": len(doc.sections),
            "tables_count": len(doc.tables),
            "compendium_preview_count": len(comp_entries),
        }

    def ingest_url(self, params: Mapping[str, object]) -> dict[str, object]:
        """Fetch an SSRF-validated public SRD URL politely and stage diff proposals."""
        url = str(params["url"]).strip()
        if not url:
            raise ValueError("URL must be non-empty.")
        raw_max_pages = params.get("max_pages", 1)
        max_pages = max(1, min(int(str(raw_max_pages)), 5))
        name = str(params["name"]).strip() if params.get("name") else None
        target_rs_id = str(params["target_ruleset_id"]) if params.get("target_ruleset_id") else None
        existing = self._resolve_existing(target_rs_id)

        ingestor = PoliteUrlIngestor(
            policy=PoliteFetchPolicy(
                max_pages_per_job=max_pages,
                min_delay_seconds=0.0,
                max_delay_seconds=0.0,
                jitter_seconds=0.0,
            )
        )
        url_job = ingestor.create_multipage_job(
            url,
            (SubpageDiscoveryCandidate(url=url, title=name or url, selected=True),),
            job_id=f"url_job_{len(self._staging_jobs) + 1}",
        )
        fetched_job = ingestor.fetch_job_sequentially(url_job, min_delay_override=0.0)
        if fetched_job.status == "paused_captcha":
            self._staging_jobs[fetched_job.job_id] = fetched_job
            return {
                "job": fetched_job.model_dump(mode="json"),
                "fetched_url": url,
                "paused_captcha": True,
            }

        merged_doc = ingestor.merge_fetched_subpages(fetched_job, sandboxed=False)
        pkg_id = (
            str(params["package_id"]).strip()
            if params.get("package_id")
            else (
                existing.manifest.package_id
                if existing is not None
                else f"url_ruleset_{len(self._staging_jobs) + 1}"
            )
        )
        safe_pkg = _safe_pkg_id(pkg_id)
        resolved_name = name or (existing.manifest.name if existing else merged_doc.title or url)
        staged = create_staging_job_from_document(
            merged_doc,
            existing_ruleset=existing,
            run_probes=True,
            package_id=safe_pkg,
            name=resolved_name,
        )
        comp_entries = tuple(extract_markdown_compendium_entries(merged_doc))
        self._staging_jobs[staged.job_id] = staged
        self._job_meta[staged.job_id] = {
            "target_ruleset_id": target_rs_id,
            "package_id": safe_pkg,
            "name": resolved_name,
        }
        self._staged_compendium[staged.job_id] = comp_entries
        return {
            "job": staged.model_dump(mode="json"),
            "fetched_url": url,
            "sections_count": len(merged_doc.sections),
            "tables_count": len(merged_doc.tables),
            "compendium_preview_count": len(comp_entries),
        }

    def workbench_get(self, job_id: str) -> dict[str, object]:
        """Return a stored StagingDiffWorkbench job."""
        if job_id not in self._staging_jobs:
            raise KeyError(f"Unknown staging job '{job_id}'.")
        return {"job": self._staging_jobs[job_id].model_dump(mode="json")}

    def workbench_review(self, params: Mapping[str, object]) -> dict[str, object]:
        """Apply a human Accept/Merge/Edit/Skip decision on a staged proposal."""
        job_id = str(params["job_id"])
        if job_id not in self._staging_jobs:
            raise KeyError(f"Unknown staging job '{job_id}'.")
        decision_raw = str(params["decision"])
        if decision_raw not in {"pending", "accepted", "merged", "edited", "skipped"}:
            raise ValueError(f"Unsupported proposal decision '{decision_raw}'.")
        edited = params.get("edited_payload")
        edited_map = cast(Mapping[str, object], edited) if isinstance(edited, Mapping) else None
        updated = review_proposal(
            self._staging_jobs[job_id],
            str(params["proposal_id"]),
            cast(ProposalDecision, decision_raw),
            edited_payload=edited_map,
            notes=str(params["notes"]) if params.get("notes") is not None else None,
        )
        self._staging_jobs[job_id] = updated
        return {"job": updated.model_dump(mode="json")}

    def workbench_bulk_accept(self, params: Mapping[str, object]) -> dict[str, object]:
        """Accept all pending high-confidence proposals without overwriting conflicts."""
        job_id = str(params["job_id"])
        if job_id not in self._staging_jobs:
            raise KeyError(f"Unknown staging job '{job_id}'.")
        min_conf = float(str(params.get("min_confidence", 0.85)))
        exclude_conflicts = bool(params.get("exclude_conflicts", True))
        updated = bulk_accept_proposals(
            self._staging_jobs[job_id],
            min_confidence=min_conf,
            exclude_conflicts=exclude_conflicts,
        )
        self._staging_jobs[job_id] = updated
        return {"job": updated.model_dump(mode="json")}

    def workbench_preview(self, params: Mapping[str, object]) -> dict[str, object]:
        """Run non-destructive Diff Workbench dry-run commit preview & linter."""
        job_id = str(params["job_id"])
        if job_id not in self._staging_jobs:
            raise KeyError(f"Unknown staging job '{job_id}'.")
        meta = self._job_meta.get(job_id, {})
        existing = self._resolve_existing(
            str(params["target_ruleset_id"])
            if params.get("target_ruleset_id")
            else meta.get("target_ruleset_id")
        )
        pkg_id = str(params.get("package_id") or meta.get("package_id") or "committed_ruleset")
        name = str(params["name"]) if params.get("name") else meta.get("name")
        preview = preview_commit(
            self._staging_jobs[job_id],
            base_ruleset=existing,
            package_id=_safe_pkg_id(pkg_id),
            name=name,
        )
        return {"preview": preview.model_dump(mode="json")}

    def workbench_commit(self, params: Mapping[str, object]) -> dict[str, object]:
        """Commit approved proposals, persist validated RulesetSchema JSON & return summary."""
        job_id = str(params["job_id"])
        if job_id not in self._staging_jobs:
            raise KeyError(f"Unknown staging job '{job_id}'.")
        meta = self._job_meta.get(job_id, {})
        existing = self._resolve_existing(
            str(params["target_ruleset_id"])
            if params.get("target_ruleset_id")
            else meta.get("target_ruleset_id")
        )
        pkg_id = _safe_pkg_id(
            str(params.get("package_id") or meta.get("package_id") or "committed_ruleset")
        )
        name = str(params["name"]) if params.get("name") else meta.get("name")

        result = commit_staging_job(
            self._staging_jobs[job_id],
            base_ruleset=existing,
            package_id=pkg_id,
            name=name,
        )
        self._staging_jobs[job_id] = result.job
        self.store.rulesets_dir.mkdir(parents=True, exist_ok=True)
        dest = self.store.rulesets_dir / f"{_safe_pkg_id(result.ruleset.manifest.package_id)}.json"
        dest.write_text(result.ruleset.model_dump_json(indent=2), encoding="utf-8")
        return {
            "package_id": result.ruleset.manifest.package_id,
            "ruleset_hash": result.ruleset_hash,
            "path": str(dest),
            "applied_proposal_ids": list(result.applied_proposal_ids),
            "skipped_proposal_ids": list(result.skipped_proposal_ids),
            "ruleset": result.ruleset.model_dump(mode="json"),
            "job": result.job.model_dump(mode="json"),
        }

    def evaluate_formula_sandbox(
        self,
        ruleset: RulesetSchema,
        params: Mapping[str, object],
        *,
        entity_ctx: Mapping[str, object] | None = None,
    ) -> dict[str, object]:
        """Evaluate an AST formula and optional deterministic randomizer roll against real VM."""
        formula = str(params.get("formula") or "0").strip() or "0"
        seed = str(params.get("seed") or "42").strip() or "42"
        ctx = dict(entity_ctx) if entity_ctx is not None else _default_entity_ctx(ruleset)
        eval_scope: dict[str, object] = {"@self": ctx}
        value = evaluate_formula(formula, eval_scope)
        explanation = explain_ast_deterministically(formula, eval_scope)

        roll_payload: dict[str, object] | None = None
        mech_id = str(params.get("resolution_id") or "").strip()
        dice_expr = str(params.get("dice_formula") or "").strip()
        rng = DeterministicRngStream(seed=seed, stream_name="studio_sandbox")

        if mech_id and mech_id in ruleset.resolutions:
            mech = ruleset.resolutions[mech_id]
            mod_val = evaluate_formula(mech.modifier_formula, eval_scope)
            target_val = (
                evaluate_formula(mech.target_formula, eval_scope)
                if mech.target_formula is not None
                else None
            )
            mod_num = float(mod_val) if isinstance(mod_val, (int, float)) else 0.0
            tgt_num = float(target_val) if isinstance(target_val, (int, float)) else None
            roll_res, _ = resolve_randomizer(
                mech.randomizer,
                rng,
                eval_scope,
                deck_specs=ruleset.decks,
                modifier_value=mod_num,
                target_value=tgt_num,
                tiers=mech.tiers,
            )
            roll_payload = roll_res.model_dump(mode="json")
        elif dice_expr:
            roll_res, _ = resolve_randomizer(
                RandomizerSpec(kind="dice_formula", formula=dice_expr),
                rng,
                eval_scope,
                modifier_value=float(value) if isinstance(value, (int, float)) else 0.0,
            )
            roll_payload = roll_res.model_dump(mode="json")

        return {
            "formula": formula,
            "value": value,
            "explanation": dataclasses.asdict(explanation),
            "roll_result": roll_payload,
        }

    def simulate_balance(
        self,
        ruleset: RulesetSchema,
        params: Mapping[str, object],
    ) -> dict[str, object]:
        """Compute exact probability curves & ruleset static linter diagnostics."""
        available = sorted(ruleset.resolutions)
        requested = str(params.get("mech_id") or "").strip()
        mech_id = (
            requested if requested in ruleset.resolutions else (available[0] if available else "")
        )
        curve = (
            analyze_resolution_probabilities(ruleset, mech_id).model_dump(mode="json")
            if mech_id
            else None
        )
        lint_report = lint_ruleset_schema(ruleset)
        return {
            "mech_id": mech_id or None,
            "available_mechanisms": available,
            "probability_curve": curve,
            "lint_report": lint_report.model_dump(mode="json"),
        }
