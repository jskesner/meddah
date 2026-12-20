"""Ruleset Ingestion, Staging Diff Workbench, Wizard, Formula & Balance Studio service."""

from __future__ import annotations

import base64
import dataclasses
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

from app.agents import LlmRequest, LlmRouter
from app.cli.studio_phase2_helpers import (
    analyze_ruleset_dependencies,
    list_paradigm_example_templates,
    rename_ruleset_property,
)
from app.ingestion import (
    BlockCategory,
    CompendiumEntry,
    FormulaClause,
    IngestionStagingJob,
    JitBlockCompiler,
    OllamaMicroProbeClient,
    ParsedDocument,
    PoliteFetchPolicy,
    PoliteUrlIngestor,
    ProbeCheckpointState,
    ProposalDecision,
    RulesetPatchSpec,
    SourceCitation,
    SourceKind,
    StagingBlockProposal,
    SubpageDiscoveryCandidate,
    SystemWizardConfig,
    TierBMicroProbeRequest,
    analyze_resolution_probabilities,
    build_formula_from_clauses,
    bulk_accept_proposals,
    check_ruleset_migration_compatibility,
    commit_staging_job,
    confirm_probe_absence,
    create_staging_job_from_document,
    explain_ruleset_formula,
    extract_markdown_compendium_entries,
    inject_subsystem_pattern,
    lint_ruleset_schema,
    list_subsystem_patterns,
    parse_csv,
    parse_document_bytes,
    parse_html,
    parse_markdown,
    parse_text,
    preview_commit,
    review_proposal,
    run_ai_architect_request,
    run_deterministic_system_wizard,
    run_monte_carlo_simulation,
    run_ruleset_schema_probes,
    run_tier_b_micro_probes,
)
from app.ruleset_vm import (
    DeterministicRngStream,
    EntityState,
    RandomizerSpec,
    RulesetSchema,
    ScalarValue,
    VmEvent,
    apply_event,
    compute_entity_view,
    evaluate_formula,
    explain_ast_deterministically,
    resolve_randomizer,
)
from app.storage import import_ruleset_package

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

    def __init__(
        self,
        store: HeadlessLibraryStore,
        *,
        url_ingestor_factory: Callable[[PoliteFetchPolicy], PoliteUrlIngestor] | None = None,
    ) -> None:
        self.store = store
        self._url_ingestor_factory = url_ingestor_factory
        self._staging_jobs: dict[str, IngestionStagingJob] = {}
        self._url_jobs: dict[str, IngestionStagingJob] = {}
        self._parsed_docs: dict[str, ParsedDocument] = {}
        self._probe_checkpoints: dict[str, ProbeCheckpointState] = {}
        self._job_meta: dict[str, dict[str, str | None]] = {}
        self._staged_compendium: dict[str, tuple[CompendiumEntry, ...]] = {}
        self._jit_compiler = JitBlockCompiler()

    def _make_ingestor(self, policy: PoliteFetchPolicy) -> PoliteUrlIngestor:
        if self._url_ingestor_factory is not None:
            return self._url_ingestor_factory(policy)
        return PoliteUrlIngestor(policy=policy)

    def _resolve_existing(self, ruleset_id: str | None) -> RulesetSchema | None:
        if ruleset_id is None or not ruleset_id.strip():
            return None
        ruleset, _ = self.store.load_ruleset(ruleset_id.strip())
        return ruleset

    def _stage_parsed_doc(
        self,
        doc: ParsedDocument,
        *,
        target_ruleset_id: str | None,
        package_id: str,
        name: str,
    ) -> tuple[IngestionStagingJob, tuple[CompendiumEntry, ...]]:
        existing = self._resolve_existing(target_ruleset_id)
        safe_pkg = _safe_pkg_id(package_id)
        job = create_staging_job_from_document(
            doc,
            existing_ruleset=existing,
            run_probes=True,
            package_id=safe_pkg,
            name=name,
        )
        comp_entries = tuple(extract_markdown_compendium_entries(doc))
        self._staging_jobs[job.job_id] = job
        self._parsed_docs[job.job_id] = doc
        self._job_meta[job.job_id] = {
            "target_ruleset_id": target_ruleset_id,
            "package_id": safe_pkg,
            "name": name,
        }
        self._staged_compendium[job.job_id] = comp_entries
        return job, comp_entries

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
        ruleset, staging_job = run_deterministic_system_wizard(cfg)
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
            "staging_job": staging_job.model_dump(mode="json"),
            "creation_graph": None,
            "lint_report": lint_report.model_dump(mode="json"),
        }

    def ingest_document(self, params: Mapping[str, object]) -> dict[str, object]:
        """Parse an uploaded/pasted document, run 14 semantic probes & open a staging job."""
        filename = str(params.get("filename") or "uploaded.md").strip() or "uploaded.md"
        kind = _infer_source_kind(filename)
        content_b64 = params.get("content_base64")
        content_text = str(params.get("content_text") or "")
        sandboxed = bool(params.get("sandboxed", True))

        if isinstance(content_b64, str) and content_b64.strip():
            raw_bytes = base64.b64decode(content_b64.strip())
            doc = parse_document_bytes(
                raw_bytes,
                source_name=filename,
                source_kind=kind,
                sandboxed=sandboxed,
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
                sandboxed=sandboxed,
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
        name = (
            str(params["name"]).strip()
            if params.get("name")
            else (existing.manifest.name if existing is not None else doc.title or filename)
        )
        job, comp_entries = self._stage_parsed_doc(
            doc,
            target_ruleset_id=target_rs_id,
            package_id=pkg_id,
            name=name,
        )
        return {
            "job": job.model_dump(mode="json"),
            "sections_count": len(doc.sections),
            "tables_count": len(doc.tables),
            "compendium_preview_count": len(comp_entries),
            "compendium_entries": [e.model_dump(mode="json") for e in comp_entries],
        }

    def discover_url(self, params: Mapping[str, object]) -> dict[str, object]:
        """Discover same-origin scoped subpages politely before fetching."""
        url = str(params["url"]).strip()
        if not url:
            raise ValueError("URL must be non-empty.")
        max_pages = max(1, min(int(str(params.get("max_pages", 10))), 25))
        max_depth = max(1, min(int(str(params.get("max_depth", 2))), 2))
        ingestor = self._make_ingestor(PoliteFetchPolicy(max_pages_per_job=max_pages))
        candidates = ingestor.discover_scoped_subpages(url, max_depth=max_depth)
        return {
            "index_url": url,
            "candidates": [c.model_dump(mode="json") for c in candidates],
        }

    def ingest_url(self, params: Mapping[str, object]) -> dict[str, object]:
        """Fetch an SSRF-validated public SRD URL politely and stage diff proposals."""
        url = str(params["url"]).strip()
        if not url:
            raise ValueError("URL must be non-empty.")
        raw_max_pages = params.get("max_pages", 5)
        max_pages = max(1, min(int(str(raw_max_pages)), 25))
        name = str(params["name"]).strip() if params.get("name") else None
        target_rs_id = str(params["target_ruleset_id"]) if params.get("target_ruleset_id") else None
        sandboxed = bool(params.get("sandboxed", True))
        existing = self._resolve_existing(target_rs_id)

        policy = PoliteFetchPolicy(max_pages_per_job=max_pages)
        ingestor = self._make_ingestor(policy)

        raw_selected = params.get("selected_urls")
        candidates: list[SubpageDiscoveryCandidate] = []
        if isinstance(raw_selected, Sequence) and not isinstance(raw_selected, (str, bytes)):
            for idx, item in enumerate(raw_selected):
                s_url = str(item).strip()
                if s_url:
                    candidates.append(
                        SubpageDiscoveryCandidate(url=s_url, title=f"Page {idx + 1}", selected=True)
                    )
        if not candidates and bool(params.get("discover_links", False)):
            candidates = list(ingestor.discover_scoped_subpages(url))
        if not candidates:
            candidates = [SubpageDiscoveryCandidate(url=url, title=name or url, selected=True)]

        url_job = ingestor.create_multipage_job(
            url,
            candidates,
            job_id=f"url_job_{len(self._staging_jobs) + len(self._url_jobs) + 1}",
        )
        delay_override = (
            float(str(params["min_delay_seconds"]))
            if params.get("min_delay_seconds") is not None
            else None
        )
        fetched_job = ingestor.fetch_job_sequentially(url_job, min_delay_override=delay_override)
        pkg_id = (
            str(params["package_id"]).strip()
            if params.get("package_id")
            else (
                existing.manifest.package_id
                if existing is not None
                else f"url_ruleset_{len(self._staging_jobs) + len(self._url_jobs) + 1}"
            )
        )
        resolved_name = name or (existing.manifest.name if existing else url)
        self._url_jobs[fetched_job.job_id] = fetched_job
        self._job_meta[fetched_job.job_id] = {
            "target_ruleset_id": target_rs_id,
            "package_id": _safe_pkg_id(pkg_id),
            "name": resolved_name,
        }
        if fetched_job.status == "paused_captcha":
            self._staging_jobs[fetched_job.job_id] = fetched_job
            return {
                "job": fetched_job.model_dump(mode="json"),
                "url_job_id": fetched_job.job_id,
                "fetched_url": url,
                "paused_captcha": True,
            }

        merged_doc = ingestor.merge_fetched_subpages(fetched_job, sandboxed=sandboxed)
        staged, comp_entries = self._stage_parsed_doc(
            merged_doc,
            target_ruleset_id=target_rs_id,
            package_id=pkg_id,
            name=name or (existing.manifest.name if existing else merged_doc.title or url),
        )
        return {
            "job": staged.model_dump(mode="json"),
            "url_job_id": fetched_job.job_id,
            "fetched_url": url,
            "sections_count": len(merged_doc.sections),
            "tables_count": len(merged_doc.tables),
            "compendium_preview_count": len(comp_entries),
            "compendium_entries": [e.model_dump(mode="json") for e in comp_entries],
        }

    def _finalize_url_recovery(
        self,
        url_job: IngestionStagingJob,
        *,
        ingestor: PoliteUrlIngestor,
        orig_job_id: str,
        sandboxed: bool,
    ) -> dict[str, object]:
        self._url_jobs[orig_job_id] = url_job
        if url_job.status == "paused_captcha":
            self._staging_jobs[orig_job_id] = url_job
            return {
                "job": url_job.model_dump(mode="json"),
                "url_job_id": orig_job_id,
                "paused_captcha": True,
                "completed_staging": False,
            }
        meta = self._job_meta.get(orig_job_id, {})
        pkg_id = meta.get("package_id") or "url_ruleset"
        target_rs_id = meta.get("target_ruleset_id")
        resolved_name = meta.get("name") or url_job.source_name
        merged_doc = ingestor.merge_fetched_subpages(url_job, sandboxed=sandboxed)
        staged, comp_entries = self._stage_parsed_doc(
            merged_doc,
            target_ruleset_id=target_rs_id,
            package_id=pkg_id,
            name=resolved_name,
        )
        return {
            "job": staged.model_dump(mode="json"),
            "url_job_id": orig_job_id,
            "paused_captcha": False,
            "completed_staging": True,
            "sections_count": len(merged_doc.sections),
            "compendium_preview_count": len(comp_entries),
        }

    def url_resume_browser_capture(self, params: Mapping[str, object]) -> dict[str, object]:
        """Option A recovery: ingest verified browser HTML and resume queue."""
        job_id = str(params["job_id"])
        url_job = self._url_jobs.get(job_id) or self._staging_jobs[job_id]
        ingestor = self._make_ingestor(PoliteFetchPolicy())
        delay_override = (
            float(str(params["min_delay_seconds"]))
            if params.get("min_delay_seconds") is not None
            else None
        )
        updated = ingestor.resume_from_user_browser_capture(
            url_job,
            url=str(params["url"]),
            captured_html=str(params["captured_html"]),
            min_delay_override=delay_override,
        )
        return self._finalize_url_recovery(
            updated,
            ingestor=ingestor,
            orig_job_id=job_id,
            sandboxed=bool(params.get("sandboxed", True)),
        )

    def url_submit_manual(self, params: Mapping[str, object]) -> dict[str, object]:
        """Option B recovery: accept manual HTML/Markdown/Text for paused subpage."""
        job_id = str(params["job_id"])
        url_job = self._url_jobs.get(job_id) or self._staging_jobs[job_id]
        ingestor = self._make_ingestor(PoliteFetchPolicy())
        delay_override = (
            float(str(params["min_delay_seconds"]))
            if params.get("min_delay_seconds") is not None
            else None
        )
        kind_raw = str(params.get("content_kind", "html"))
        ckind: Literal["html", "markdown", "txt", "pdf"] = (
            cast(Literal["html", "markdown", "txt", "pdf"], kind_raw)
            if kind_raw in {"html", "markdown", "txt", "pdf"}
            else "html"
        )
        updated = ingestor.submit_manual_subpage_content(
            url_job,
            url=str(params["url"]),
            raw_content=str(params["raw_content"]),
            content_kind=ckind,
            min_delay_override=delay_override,
        )
        return self._finalize_url_recovery(
            updated,
            ingestor=ingestor,
            orig_job_id=job_id,
            sandboxed=bool(params.get("sandboxed", True)),
        )

    def url_skip_subpage(self, params: Mapping[str, object]) -> dict[str, object]:
        """Option C recovery: skip blocked URL and continue remaining pages."""
        job_id = str(params["job_id"])
        url_job = self._url_jobs.get(job_id) or self._staging_jobs[job_id]
        ingestor = self._make_ingestor(PoliteFetchPolicy())
        delay_override = (
            float(str(params["min_delay_seconds"]))
            if params.get("min_delay_seconds") is not None
            else None
        )
        updated = ingestor.skip_paused_subpage(
            url_job,
            url=str(params["url"]),
            min_delay_override=delay_override,
        )
        return self._finalize_url_recovery(
            updated,
            ingestor=ingestor,
            orig_job_id=job_id,
            sandboxed=bool(params.get("sandboxed", True)),
        )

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
        out_pkg = _safe_pkg_id(result.ruleset.manifest.package_id)
        dest = self.store.rulesets_dir / f"{out_pkg}.json"
        dest.write_text(result.ruleset.model_dump_json(indent=2), encoding="utf-8")

        staged_entries = self._staged_compendium.get(job_id, ())
        comp_dest = self.store.rulesets_dir / f"{out_pkg}.compendium.json"
        comp_payload = [e.model_dump(mode="json") for e in staged_entries]
        comp_dest.write_text(json.dumps(comp_payload, indent=2) + "\n", encoding="utf-8")

        rt = getattr(self.store, "_active_runtime", None)
        if rt is not None and staged_entries:
            active_pkg = rt.engine.ruleset.manifest.package_id
            if active_pkg == out_pkg or bool(params.get("sync_active_session", False)):
                for entry in staged_entries:
                    rt.compendium_index.upsert_entry(entry)

        return {
            "package_id": result.ruleset.manifest.package_id,
            "ruleset_hash": result.ruleset_hash,
            "path": str(dest),
            "compendium_path": str(comp_dest),
            "persisted_compendium_count": len(staged_entries),
            "applied_proposal_ids": list(result.applied_proposal_ids),
            "skipped_proposal_ids": list(result.skipped_proposal_ids),
            "ruleset": result.ruleset.model_dump(mode="json"),
            "job": result.job.model_dump(mode="json"),
        }

    def workbench_confirm_absence(self, params: Mapping[str, object]) -> dict[str, object]:
        """Confirm a probe domain is intentionally absent/dormant in the Staging Diff Workbench."""
        job_id = str(params["job_id"])
        if job_id not in self._staging_jobs:
            raise KeyError(f"Unknown staging job '{job_id}'.")
        updated = confirm_probe_absence(self._staging_jobs[job_id], str(params["domain_id"]))
        self._staging_jobs[job_id] = updated
        return {"job": updated.model_dump(mode="json")}

    def workbench_run_tier_b_probes(
        self,
        params: Mapping[str, object],
        *,
        micro_probe_fn: Callable[[TierBMicroProbeRequest], Mapping[str, object]] | None = None,
    ) -> dict[str, object]:
        """Execute checkpointed Tier-B micro-probes (safe deterministic fallback if offline)."""
        job_id = str(params["job_id"])
        if job_id not in self._staging_jobs:
            raise KeyError(f"Unknown staging job '{job_id}'.")
        job = self._staging_jobs[job_id]
        doc = self._parsed_docs.get(job_id)
        if doc is None:
            doc = parse_text(job.source_name, source_name=job.source_name)
        client = OllamaMicroProbeClient(
            base_url=str(params.get("ollama_base_url") or "http://127.0.0.1:11434"),
            model=str(params.get("model") or "qwen2.5:7b-instruct"),
        )
        fn = micro_probe_fn
        if fn is None:

            def _safe_call(req: TierBMicroProbeRequest) -> Mapping[str, object]:
                try:
                    return client(req)
                except Exception as exc:
                    raise ValueError(f"Tier B probe fallback: {exc}") from exc

            fn = _safe_call

        max_dom = (
            max(1, int(str(params["max_domains_per_call"])))
            if params.get("max_domains_per_call") is not None
            else None
        )
        results, checkpoint = run_tier_b_micro_probes(
            doc,
            micro_probe_fn=fn,
            checkpoint=self._probe_checkpoints.get(job_id),
            max_domains_per_call=max_dom,
        )
        self._probe_checkpoints[job_id] = checkpoint
        updated_job = job.model_copy(update={"probe_results": results})
        self._staging_jobs[job_id] = updated_job
        return {
            "job": updated_job.model_dump(mode="json"),
            "checkpoint": checkpoint.model_dump(mode="json"),
        }

    def jit_compile_entry(self, params: Mapping[str, object]) -> dict[str, object]:
        """JIT-compile a single CompendiumEntry into a verified Ruleset VM block."""
        rs = self._resolve_existing(str(params["ruleset_id"]) if params.get("ruleset_id") else None)
        if isinstance(params.get("entry"), Mapping):
            entry = CompendiumEntry.model_validate(
                dict(cast(Mapping[str, object], params["entry"]))
            )
        else:
            job_id = str(params["job_id"])
            entry_id = str(params["entry_id"])
            staged = self._staged_compendium.get(job_id, ())
            found = next((e for e in staged if e.entry_id == entry_id), None)
            if found is None:
                raise KeyError(f"Unknown compendium entry '{entry_id}' in job '{job_id}'.")
            entry = found
        compiled = self._jit_compiler.compile_entry(entry, ruleset=rs)
        return {"compiled": compiled.model_dump(mode="json")}

    def jit_batch_compile(self, params: Mapping[str, object]) -> dict[str, object]:
        """Batch-compile all staged or supplied CompendiumEntry items into VM blocks."""
        rs = self._resolve_existing(str(params["ruleset_id"]) if params.get("ruleset_id") else None)
        raw_entries = params.get("entries")
        if isinstance(raw_entries, Sequence) and not isinstance(raw_entries, (str, bytes)):
            entries = [
                CompendiumEntry.model_validate(dict(cast(Mapping[str, object], e)))
                for e in raw_entries
                if isinstance(e, Mapping)
            ]
        else:
            job_id = str(params["job_id"])
            entries = list(self._staged_compendium.get(job_id, ()))
        compiled = self._jit_compiler.batch_compile(entries, ruleset=rs)
        return {
            "compiled_count": len(compiled),
            "compiled": [c.model_dump(mode="json") for c in compiled],
        }

    def list_patterns(self) -> dict[str, object]:
        """Return curated deterministic subsystem pattern macros."""
        return {"patterns": [p.model_dump(mode="json") for p in list_subsystem_patterns()]}

    def _resolve_target_or_active_ruleset(self, params: Mapping[str, object]) -> RulesetSchema:
        if isinstance(params.get("ruleset"), Mapping):
            return RulesetSchema.model_validate(dict(cast(Mapping[str, object], params["ruleset"])))
        if params.get("ruleset_id"):
            rs, _ = self.store.load_ruleset(str(params["ruleset_id"]))
            return rs
        rt = self.store.ensure_active_runtime()
        return rt.engine.ruleset

    def inject_pattern(self, params: Mapping[str, object]) -> dict[str, object]:
        """Inject a deterministic subsystem macro & stage diff proposals."""
        rs = self._resolve_target_or_active_ruleset(params)
        pattern_id = str(params["pattern_id"])
        raw_cfg = params.get("pattern_params")
        cfg = cast(Mapping[str, object], raw_cfg) if isinstance(raw_cfg, Mapping) else {}
        res = inject_subsystem_pattern(rs, pattern_id, cfg)
        self._staging_jobs[res.staging_job.job_id] = res.staging_job
        self._job_meta[res.staging_job.job_id] = {
            "target_ruleset_id": rs.manifest.package_id,
            "package_id": rs.manifest.package_id,
            "name": rs.manifest.name,
        }
        return {
            "job": res.staging_job.model_dump(mode="json"),
            "impacted_keys": list(res.impacted_keys),
            "validation_errors": list(res.validation_errors),
            "proposed_ruleset": res.proposed_ruleset.model_dump(mode="json"),
        }

    def run_ai_architect(
        self,
        params: Mapping[str, object],
        *,
        llm_router: LlmRouter | None = None,
    ) -> dict[str, object]:
        """Run scoped AI Ruleset Co-Designer patch synthesis & stage diff proposals."""
        rs = self._resolve_target_or_active_ruleset(params)
        user_req = str(
            params.get("prompt") or params.get("request") or "Add a utility action"
        ).strip()
        raw_patch = params.get("patch_override")

        def _patch_fn(scoped: object) -> RulesetPatchSpec:
            if isinstance(raw_patch, Mapping):
                return RulesetPatchSpec.model_validate(dict(cast(Mapping[str, object], raw_patch)))
            if llm_router is not None and llm_router.config.tier != "tier_a_none":
                prompt_text = str(getattr(scoped, "prompt_text", user_req))
                resp = llm_router.complete(
                    LlmRequest(
                        task_id="ruleset_co_designer",
                        prompt_text=prompt_text,
                        json_schema=RulesetPatchSpec.model_json_schema(),
                    )
                )
                if resp.parsed_json is not None:
                    try:
                        return RulesetPatchSpec.model_validate(resp.parsed_json)
                    except Exception:
                        pass
            first_pool = next(iter(sorted(rs.resource_pools)), "vitality")
            return inject_subsystem_pattern(
                rs,
                "threat_doom_clock",
                {"clock_key": "tension" if first_pool else "clock"},
            ).patch

        res = run_ai_architect_request(rs, user_req, llm_patch_fn=_patch_fn)
        self._staging_jobs[res.staging_job.job_id] = res.staging_job
        self._job_meta[res.staging_job.job_id] = {
            "target_ruleset_id": rs.manifest.package_id,
            "package_id": rs.manifest.package_id,
            "name": rs.manifest.name,
        }
        return {
            "job": res.staging_job.model_dump(mode="json"),
            "patch": res.patch.model_dump(mode="json"),
            "impacted_keys": list(res.impacted_keys),
            "validation_errors": list(res.validation_errors),
            "proposed_ruleset": res.proposed_ruleset.model_dump(mode="json"),
        }

    def stage_ruleset_archive_import(
        self,
        archive_path: Path,
        *,
        target_ruleset_id: str | None = None,
    ) -> dict[str, object]:
        """Unpack a `.rpgrules` archive and stage its blocks in the Diff Workbench."""
        incoming_rs, manifest = import_ruleset_package(Path(archive_path))
        existing_rs: RulesetSchema | None = None
        if target_ruleset_id:
            try:
                existing_rs, _ = self.store.load_ruleset(target_ruleset_id)
            except KeyError:
                existing_rs = None
        elif self.store.active_engine is not None:
            existing_rs = self.store.active_engine.ruleset

        proposals: list[StagingBlockProposal] = []
        citation = SourceCitation(
            source_name=Path(archive_path).name,
            source_kind="rpgrules",
        )
        categories: list[tuple[str, Mapping[str, object], Mapping[str, object]]] = [
            ("property", incoming_rs.properties, existing_rs.properties if existing_rs else {}),
            (
                "resource_pool",
                incoming_rs.resource_pools,
                existing_rs.resource_pools if existing_rs else {},
            ),
            ("resolution", incoming_rs.resolutions, existing_rs.resolutions if existing_rs else {}),
            ("condition", incoming_rs.conditions, existing_rs.conditions if existing_rs else {}),
            ("action", incoming_rs.actions, existing_rs.actions if existing_rs else {}),
            ("event_hook", incoming_rs.event_hooks, existing_rs.event_hooks if existing_rs else {}),
            ("deck", incoming_rs.decks, existing_rs.decks if existing_rs else {}),
            ("form", incoming_rs.forms, existing_rs.forms if existing_rs else {}),
        ]
        # Stage top-level singletons (declared_primitives, flow_config, covert_ops).
        singleton_items: list[tuple[str, str, dict[str, object], dict[str, object] | None]] = []
        if incoming_rs.declared_primitives:
            singleton_items.append(
                (
                    "manifest",
                    "declared_primitives",
                    {"declared_primitives": list(incoming_rs.declared_primitives)},
                    {"declared_primitives": list(existing_rs.declared_primitives)}
                    if existing_rs is not None
                    else None,
                )
            )
        inc_flow = incoming_rs.flow_config.model_dump(mode="json")
        ex_flow = existing_rs.flow_config.model_dump(mode="json") if existing_rs else None
        if ex_flow is None or inc_flow != ex_flow:
            singleton_items.append(("flow_config", "flow_config", inc_flow, ex_flow))
        if incoming_rs.covert_ops is not None:
            inc_cov = incoming_rs.covert_ops.model_dump(mode="json")
            ex_cov = (
                existing_rs.covert_ops.model_dump(mode="json")
                if existing_rs and existing_rs.covert_ops is not None
                else None
            )
            singleton_items.append(("covert_ops", "covert_ops", inc_cov, ex_cov))
        for cat, key, prop_payload, ex_payload in singleton_items:
            diff_status_s: Literal["NEW", "MODIFIED", "UNCHANGED"] = (
                "NEW"
                if ex_payload is None
                else ("UNCHANGED" if ex_payload == prop_payload else "MODIFIED")
            )
            proposals.append(
                StagingBlockProposal(
                    proposal_id=f"stage_{cat}_{key}_{len(proposals) + 1:04d}",
                    block_category=cast(BlockCategory, cat),
                    block_key=f"{cat}:{key}",
                    proposed_payload=prop_payload,
                    confidence_score=1.0,
                    source_citation=citation,
                    diff_status=diff_status_s,
                    decision="pending",
                )
            )
        for cat, inc_map, ex_map in categories:
            for key in sorted(inc_map):
                inc_dump = cast(object, inc_map[key])
                prop_payload = (
                    inc_dump.model_dump(mode="json")  # type: ignore[union-attr]
                    if hasattr(inc_dump, "model_dump")
                    else {}
                )
                ex_dump = cast(object | None, ex_map.get(key))
                ex_payload = (
                    ex_dump.model_dump(mode="json")  # type: ignore[union-attr]
                    if ex_dump is not None and hasattr(ex_dump, "model_dump")
                    else None
                )
                diff_status: Literal["NEW", "MODIFIED", "UNCHANGED"] = (
                    "NEW"
                    if ex_payload is None
                    else ("UNCHANGED" if ex_payload == prop_payload else "MODIFIED")
                )
                proposals.append(
                    StagingBlockProposal(
                        proposal_id=f"rpgrules_{cat}_{key}",
                        block_category=cast(
                            Literal[
                                "property",
                                "resource_pool",
                                "resolution",
                                "condition",
                                "action",
                                "form",
                            ],
                            cat,
                        ),
                        block_key=key,
                        proposed_payload=prop_payload,
                        existing_payload=ex_payload,
                        diff_status=diff_status,
                        confidence_score=1.0,
                        source_citation=citation,
                    )
                )

        job_id = f"job_rpgrules_{incoming_rs.manifest.package_id}_{len(self._staging_jobs) + 1}"
        job = IngestionStagingJob(
            job_id=job_id,
            source_name=Path(archive_path).name,
            source_kind="rpgrules",
            proposals=tuple(proposals),
        )
        self._staging_jobs[job_id] = job
        self._job_meta[job_id] = {
            "target_ruleset_id": (
                existing_rs.manifest.package_id
                if existing_rs is not None
                else incoming_rs.manifest.package_id
            ),
            "package_id": incoming_rs.manifest.package_id,
            "name": incoming_rs.manifest.name,
        }
        return {
            "job": job.model_dump(mode="json"),
            "manifest": manifest.model_dump(mode="json"),
        }

    def build_formula(self, params: Mapping[str, object]) -> dict[str, object]:
        """Compile structured FormulaClause nodes into an AST expression & explanation."""
        raw_clauses = params.get("clauses") or ()
        if not isinstance(raw_clauses, Sequence) or isinstance(raw_clauses, (str, bytes)):
            raise ValueError("Missing 'clauses' sequence.")
        clauses = [
            FormulaClause.model_validate(dict(cast(Mapping[str, object], c)))
            for c in raw_clauses
            if isinstance(c, Mapping)
        ]
        comb_raw = str(params.get("combine_op") or "&&")
        comb: Literal["&&", "||", "+"] = (
            cast(Literal["&&", "||", "+"], comb_raw) if comb_raw in {"&&", "||", "+"} else "&&"
        )
        formula = build_formula_from_clauses(clauses, combine_op=comb)
        rs = self._resolve_target_or_active_ruleset(params)
        expl = explain_ruleset_formula(formula, {"@self": _default_entity_ctx(rs)})
        return {"formula": formula, "explanation": dataclasses.asdict(expl)}

    def run_monte_carlo(self, params: Mapping[str, object]) -> dict[str, object]:
        """Run deterministic Monte Carlo TTK & deadlock simulation on a RulesetSchema."""
        rs = self._resolve_target_or_active_ruleset(params)
        base_props: dict[str, ScalarValue] = {
            pid: p.default_value for pid, p in rs.properties.items() if p.formula is None
        }
        pools: dict[str, int] = {
            k: (p.default_current if isinstance(p.default_current, int) else 10)
            for k, p in rs.resource_pools.items()
        }
        attacker = EntityState(
            entity_id="sim_attacker",
            name="Attacker",
            is_player_controlled=True,
            base_properties=base_props,
            pools=pools,
        )
        defender = EntityState(
            entity_id="sim_defender",
            name="Defender",
            base_properties=base_props,
            pools=pools,
        )
        avail_actions = sorted(rs.actions)
        att_action = str(
            params.get("attacker_action_id") or (avail_actions[0] if avail_actions else "")
        )
        def_raw = params.get("defender_action_id")
        def_action = str(def_raw) if isinstance(def_raw, str) and def_raw.strip() else None
        vit_pool = str(
            params.get("vitality_pool_id") or next(iter(sorted(rs.resource_pools)), "vitality")
        )
        trials = max(1, min(int(str(params.get("trials", 50))), 1000))
        max_rounds = max(1, min(int(str(params.get("max_rounds", 30))), 100))
        seed = str(params.get("seed") or "meddah-sim")
        report = run_monte_carlo_simulation(
            rs,
            attacker,
            defender,
            attacker_action_id=att_action,
            defender_action_id=def_action,
            vitality_pool_id=vit_pool,
            trials=trials,
            max_rounds=max_rounds,
            seed=seed,
        )
        return report.model_dump(mode="json")

    def hot_reload_campaign(self, params: Mapping[str, object]) -> dict[str, object]:
        """Hot-reload a RulesetSchema into the active campaign after migration validation."""
        rt = self.store.ensure_active_runtime()
        new_rs = self._resolve_target_or_active_ruleset(params)
        old_hash = rt.engine.ruleset.content_hash()
        checkpoint = rt.engine.create_checkpoint(label="pre_ruleset_migration")
        report = check_ruleset_migration_compatibility(rt.engine.ruleset, new_rs, rt.engine.state)
        if not report.compatible:
            raise ValueError("; ".join(report.warnings) or "Ruleset graph invalid for hot-reload.")

        next_state = report.migrated_state
        raw_defaults = params.get("default_overrides")
        clean_overrides: dict[str, int | float | bool | str] = {}
        if isinstance(raw_defaults, Mapping) and raw_defaults:
            for k, v in raw_defaults.items():
                if str(k) in new_rs.properties and isinstance(v, (int, float, bool, str)):
                    clean_overrides[str(k)] = v
        prop_defaults: dict[str, int | float | bool | str] = {
            pid: prop.default_value
            for pid, prop in new_rs.properties.items()
            if prop.formula is None and isinstance(prop.default_value, (int, float, bool, str))
        }
        pool_defaults: dict[str, int] = {
            pid: (
                pool.default_current
                if isinstance(pool.default_current, int)
                and not isinstance(pool.default_current, bool)
                else 0
            )
            for pid, pool in new_rs.resource_pools.items()
        }
        ent_prop_updates: dict[str, dict[str, int | float | bool | str]] = {}
        ent_pool_updates: dict[str, dict[str, int]] = {}
        for eid, mig_ent in next_state.entities.items():
            orig_ent = rt.engine.state.entities.get(eid)
            p_diff: dict[str, int | float | bool | str] = {}
            pool_diff: dict[str, int] = {}
            for k, v in mig_ent.base_properties.items():
                if (orig_ent is None or orig_ent.base_properties.get(k) != v) and isinstance(
                    v, (int, float, bool, str)
                ):
                    p_diff[k] = v
            for k, v in clean_overrides.items():
                p_diff[k] = v
            for k, v in mig_ent.pools.items():
                if orig_ent is None or orig_ent.pools.get(k) != v:
                    pool_diff[k] = v
            if p_diff:
                ent_prop_updates[eid] = p_diff
            if pool_diff:
                ent_pool_updates[eid] = pool_diff

        mig_evt = VmEvent(
            event_id=f"evt_mig_{len(rt.engine.event_log) + 1:06d}",
            event_type="RULESET_MIGRATED",
            actor_id="gm",
            payload={
                "package_id": new_rs.manifest.package_id,
                "old_hash": old_hash,
                "new_hash": new_rs.content_hash(),
                "property_defaults": prop_defaults,
                "pool_defaults": pool_defaults,
                "default_overrides": clean_overrides,
                "entity_property_updates": ent_prop_updates,
                "entity_pool_updates": ent_pool_updates,
            },
        )
        next_state = apply_event(new_rs, rt.engine.state, mig_evt)
        rt.engine.ruleset = new_rs
        rt.engine.state = next_state
        rt.engine.event_log.append(mig_evt)
        (rt.campaign_dir / "ruleset.json").write_text(
            new_rs.model_dump_json(indent=2), encoding="utf-8"
        )
        if rt.event_store.pins_path.is_file():
            cur_pins = rt.event_store.get_pins()
            rt.event_store.update_pins(
                cur_pins.model_copy(
                    update={
                        "ruleset_id": new_rs.manifest.package_id,
                        "ruleset_hash": new_rs.content_hash(),
                    }
                )
            )
        rt.engine.campaign = rt.engine.campaign.model_copy(
            update={
                "ruleset_id": new_rs.manifest.package_id,
                "ruleset_hash": new_rs.content_hash(),
            }
        )
        camp_meta_file = rt.campaign_dir / "campaign.json"
        if camp_meta_file.is_file():
            camp_meta_file.write_text(
                rt.engine.campaign.model_dump_json(indent=2), encoding="utf-8"
            )
        self.store._persist_active_engine()
        return {
            "checkpoint": checkpoint.model_dump(mode="json"),
            "migration_report": report.model_dump(mode="json"),
            "ruleset_hash": new_rs.content_hash(),
            "lint_report": lint_ruleset_schema(new_rs).model_dump(mode="json"),
        }

    def analyze_dependencies(self, params: Mapping[str, object]) -> dict[str, object]:
        """Analyze property/mechanic dependency edges & §1.0 module readiness."""
        rs = self._resolve_target_or_active_ruleset(params)
        return analyze_ruleset_dependencies(rs)

    def rename_property(self, params: Mapping[str, object]) -> dict[str, object]:
        """Atomically rename a ruleset property & propagate `@self`/`@target` AST references."""
        rs = self._resolve_target_or_active_ruleset(params)
        updated = rename_ruleset_property(rs, str(params["old_id"]), str(params["new_id"]))
        saved_path: str | None = None
        if bool(params.get("save_to_library", True)):
            pkg = _safe_pkg_id(updated.manifest.package_id)
            self.store.rulesets_dir.mkdir(parents=True, exist_ok=True)
            dest = self.store.rulesets_dir / f"{pkg}.json"
            dest.write_text(updated.model_dump_json(indent=2), encoding="utf-8")
            saved_path = str(dest)
        return {
            "ruleset": updated.model_dump(mode="json"),
            "ruleset_hash": updated.content_hash(),
            "path": saved_path,
            "lint_report": lint_ruleset_schema(updated).model_dump(mode="json"),
        }

    def list_paradigm_examples(self) -> dict[str, object]:
        """Return 7 core resolution paradigm example templates."""
        return {"examples": list_paradigm_example_templates()}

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
