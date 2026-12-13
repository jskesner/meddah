"""Layered Content Safety Pipeline & Instant X-Card Rewind Controller (ADR-0080)."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from app.ruleset_vm import MeddahModuleManifest, ModuleProvides, RulesetSchema
from app.safety.contracts import (
    AnonymousSessionSafetyContract,
    SafetyActionTaken,
    SafetyBoundaryKind,
    SafetyCheckResult,
    SafetyFilterHitRecord,
    SafetyModality,
    TriggerBoundaryEntry,
    XCardEventRecord,
    XCardMode,
)
from app.safety.safety_rewrite_filter import (
    BUILTIN_TRIGGER_TAXONOMY,
    compile_safety_prompt_directives,
    scan_text_against_contract,
    substitute_text_for_lines,
)
from app.storage import CampaignEventStore

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="layered_content_safety",
    spec_section="1.10",
    label="Layered Content Safety Pipeline & Instant X-Card",
    requires_primitives=(),
    provides=ModuleProvides(
        commands=("xcard", "veil", "rewind"),
        ui_panels=("xcard_panic_bar", "safety_filter_log_local"),
        schema_blocks=("SafetyCheckResult", "XCardEventRecord", "AccessibilityProfile"),
    ),
    scope="campaign",
    ai_dependency="none",
)

DEFAULT_FADE_TO_BLACK = "[Scene fades to black and transitions forward.]"
DEFAULT_REFUSAL_STUB = "[The scene shifts quietly onward without graphic detail.]"

_REFUSAL_MARKERS: tuple[str, ...] = (
    "i cannot fulfill",
    "i'm sorry, i can't",
    "i cannot generate",
    "against my safety",
    "as an ai language model",
    "violates content policy",
    "i am unable to assist with that request",
)


def is_provider_refusal(text: str) -> bool:
    """Return True if an upstream AI provider returned a safety/policy refusal string."""
    lowered = text.strip().lower()
    return any(marker in lowered for marker in _REFUSAL_MARKERS)


class LayeredSafetyPipeline:
    """Coordinates prompt directives, output filtering, refusal recovery, media checks & X-Card."""

    def __init__(
        self,
        contract: AnonymousSessionSafetyContract,
        *,
        classifier_fn: Callable[[str], Sequence[str]] | None = None,
    ) -> None:
        self.contract = contract
        self._classifier_fn = classifier_fn
        self.local_hit_log: list[SafetyFilterHitRecord] = []
        self.xcard_history: list[XCardEventRecord] = []
        self._hit_seq = 0
        self._xcard_seq = 0

    def system_prompt_directive(self) -> str:
        """Render the current Rating + Lines & Veils system prompt injection block."""
        return compile_safety_prompt_directives(self.contract)

    def _record_hits(
        self,
        modality: SafetyModality,
        triggers: Sequence[str],
        terms: Sequence[str],
        boundary: SafetyBoundaryKind,
        action_taken: SafetyActionTaken,
    ) -> tuple[SafetyFilterHitRecord, ...]:
        created: list[SafetyFilterHitRecord] = []
        eff_triggers = triggers or ("classifier",)
        for idx, trig in enumerate(eff_triggers):
            self._hit_seq += 1
            term = terms[idx] if idx < len(terms) else (terms[0] if terms else trig)
            rec = SafetyFilterHitRecord(
                hit_id=f"hit_{self._hit_seq:06d}",
                modality=modality,
                matched_trigger_id=trig,
                boundary=boundary,
                matched_term=term,
                action_taken=action_taken,
                sequence_no=self._hit_seq,
            )
            self.local_hit_log.append(rec)
            created.append(rec)
        return tuple(created)

    def _scan_with_classifier(
        self,
        text: str,
    ) -> tuple[tuple[str, ...], tuple[str, ...], SafetyBoundaryKind]:
        triggers, terms, boundary = scan_text_against_contract(text, self.contract)
        extra_triggers: list[str] = list(triggers)
        eff_boundary = boundary
        if self._classifier_fn is not None:
            for clf_trig in self._classifier_fn(text):
                if clf_trig and clf_trig not in extra_triggers:
                    extra_triggers.append(clf_trig)
                    if eff_boundary == "allow":
                        eff_boundary = "veil"
        return tuple(extra_triggers), terms, eff_boundary

    def filter_narrative_output(
        self,
        text: str,
        *,
        regenerate_fn: Callable[[str], str] | None = None,
        rephrase_fn: Callable[[str], str] | None = None,
        prefer_substitution: bool = False,
    ) -> SafetyCheckResult:
        """Apply refusal recovery, fast keyword/classifier filtering, 1-shot retry & veil."""
        if is_provider_refusal(text):
            if rephrase_fn is not None:
                retried = rephrase_fn(self.system_prompt_directive())
                if not is_provider_refusal(retried):
                    triggers, _, boundary = self._scan_with_classifier(retried)
                    if boundary == "allow" and not triggers:
                        recs = self._record_hits(
                            "text",
                            ("provider_refusal",),
                            ("refusal",),
                            "veil",
                            "regenerated",
                        )
                        return SafetyCheckResult(
                            allowed=True,
                            action_taken="regenerated",
                            output_text=retried,
                            regenerated=True,
                            provider_refusal_recovered=True,
                            hit_records=recs,
                        )
            recs = self._record_hits(
                "text",
                ("provider_refusal",),
                ("refusal",),
                "veil",
                "provider_refusal_stub",
            )
            return SafetyCheckResult(
                allowed=True,
                action_taken="provider_refusal_stub",
                output_text=DEFAULT_REFUSAL_STUB,
                provider_refusal_recovered=True,
                hit_records=recs,
            )

        triggers, terms, boundary = self._scan_with_classifier(text)
        if boundary == "allow" and not triggers:
            return SafetyCheckResult(allowed=True, action_taken="allow", output_text=text)

        if regenerate_fn is not None:
            reinforced_prompt = (
                f"{self.system_prompt_directive()}\nREGENERATE WITHOUT: {', '.join(triggers)}."
            )
            regen_text = regenerate_fn(reinforced_prompt)
            if not is_provider_refusal(regen_text):
                regen_triggers, _, regen_boundary = self._scan_with_classifier(regen_text)
                if regen_boundary == "allow" and not regen_triggers:
                    recs = self._record_hits("text", triggers, terms, boundary, "regenerated")
                    return SafetyCheckResult(
                        allowed=True,
                        action_taken="regenerated",
                        output_text=regen_text,
                        matched_triggers=triggers,
                        matched_terms=terms,
                        regenerated=True,
                        hit_records=recs,
                    )

        if prefer_substitution and boundary == "line":
            sub_text, sub_trigs, sub_terms = substitute_text_for_lines(text, self.contract)
            eff_trigs = sub_trigs or triggers
            eff_terms = sub_terms or terms
            recs = self._record_hits("text", eff_trigs, eff_terms, boundary, "substituted")
            return SafetyCheckResult(
                allowed=True,
                action_taken="substituted",
                output_text=sub_text,
                matched_triggers=eff_trigs,
                matched_terms=eff_terms,
                hit_records=recs,
            )

        recs = self._record_hits("text", triggers, terms, boundary, "veiled")
        return SafetyCheckResult(
            allowed=True,
            action_taken="veiled",
            output_text=DEFAULT_FADE_TO_BLACK,
            matched_triggers=triggers,
            matched_terms=terms,
            hit_records=recs,
        )

    def check_media_prompt(
        self,
        prompt: str,
        *,
        modality: SafetyModality = "image_prompt",
    ) -> SafetyCheckResult:
        """Enforce the shared ADR-0080 safety contract on outgoing Image or TTS prompts."""
        triggers, terms, boundary = self._scan_with_classifier(prompt)
        if boundary == "allow" and not triggers:
            return SafetyCheckResult(allowed=True, action_taken="allow", output_text=prompt)

        if boundary == "line":
            safe_prompt, sub_trigs, sub_terms = substitute_text_for_lines(prompt, self.contract)
            eff_trigs = sub_trigs or triggers
            eff_terms = sub_terms or terms
            recs = self._record_hits(modality, eff_trigs, eff_terms, "line", "blocked")
            return SafetyCheckResult(
                allowed=False,
                action_taken="blocked",
                output_text=safe_prompt,
                matched_triggers=eff_trigs,
                matched_terms=eff_terms,
                hit_records=recs,
            )

        recs = self._record_hits(modality, triggers, terms, "veil", "veiled")
        return SafetyCheckResult(
            allowed=False,
            action_taken="veiled",
            output_text=DEFAULT_FADE_TO_BLACK,
            matched_triggers=triggers,
            matched_terms=terms,
            hit_records=recs,
        )

    def trigger_xcard(
        self,
        *,
        mode: XCardMode = "pause_and_rewrite",
        anonymous: bool = True,
        actor_seat_id: str | None = None,
        excluded_topic: str | None = None,
        excluded_keywords: Sequence[str] = (),
        event_store: CampaignEventStore | None = None,
        ruleset: RulesetSchema | None = None,
        rewind_beats: int = 1,
        branch_id: str | None = None,
    ) -> XCardEventRecord:
        """Immediately halt active generation, append anonymous Lines, and rewind beat if backed."""
        self._xcard_seq += 1
        added_entry: TriggerBoundaryEntry | None = None

        if excluded_topic:
            cleaned_id = re_slug(excluded_topic)
            if cleaned_id in BUILTIN_TRIGGER_TAXONOMY:
                base = BUILTIN_TRIGGER_TAXONOMY[cleaned_id]
                merged_kw = tuple(sorted(set(base.keywords) | set(excluded_keywords)))
                added_entry = base.model_copy(update={"boundary": "line", "keywords": merged_kw})
            else:
                kw_tuple = tuple(sorted({excluded_topic.lower(), *excluded_keywords}))
                added_entry = TriggerBoundaryEntry(
                    trigger_id=cleaned_id,
                    label=excluded_topic,
                    boundary="line",
                    keywords=kw_tuple,
                    custom=True,
                )

            existing_lines = {entry.trigger_id: entry for entry in self.contract.lines}
            existing_lines[added_entry.trigger_id] = added_entry
            remaining_veils = tuple(
                v for v in self.contract.veils if v.trigger_id != added_entry.trigger_id
            )
            self.contract = self.contract.model_copy(
                update={
                    "lines": tuple(existing_lines[k] for k in sorted(existing_lines)),
                    "veils": remaining_veils,
                }
            )

        rewound_to_seq: int | None = None
        if (
            mode in {"pause_and_rewrite", "rewind_beat"}
            and event_store is not None
            and ruleset is not None
        ):
            ckpt = event_store.undo_last_events(ruleset, count=rewind_beats, branch_id=branch_id)
            rewound_to_seq = ckpt.event_seq

        fade_text = DEFAULT_FADE_TO_BLACK if mode == "fast_forward_veil" else ""
        record = XCardEventRecord(
            xcard_id=f"xcard_{self._xcard_seq:06d}",
            mode=mode,
            anonymous=anonymous,
            actor_seat_id=None if anonymous else actor_seat_id,
            added_line_trigger=added_entry,
            rewound_to_seq=rewound_to_seq,
            halted_streams=("ai_text", "tts", "image"),
            fade_text=fade_text,
        )
        self.xcard_history.append(record)
        return record

    def export_public_status(self) -> dict[str, object]:
        """Return safe non-attributable safety summary (never leaks local_hit_log)."""
        return {
            "rating": self.contract.rating.model_dump(mode="json"),
            "line_count": len(self.contract.lines),
            "veil_count": len(self.contract.veils),
            "xcard_count": len(self.xcard_history),
        }


def re_slug(value: str) -> str:
    """Normalize a topic label into a deterministic lowercase trigger slug."""
    chars = [ch.lower() if ch.isalnum() else "_" for ch in value.strip()]
    collapsed = "".join(chars).strip("_")
    while "__" in collapsed:
        collapsed = collapsed.replace("__", "_")
    return collapsed or "custom_trigger"
