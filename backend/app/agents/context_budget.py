"""4k-8k Context Budget Assembler with fixed 40/25/20/15 section weights (ADR-0079)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.ruleset_vm.module_registry import MeddahModuleManifest, ModuleProvides
from app.storage.usage_ledger import estimate_tokens

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="context_budget",
    spec_section="2.1.29",
    label="Bounded 4k-8k Token JIT Micro-Prompt Context Assembler",
    requires_primitives=(),
    provides=ModuleProvides(
        schema_blocks=("ContextBudgetConfig", "ContextSectionInput", "AssembledMicroPrompt"),
    ),
    scope="campaign",
    ai_dependency="none",
)


class ContextBudgetConfig(BaseModel):
    """Fixed token budget allocation for Tier-B 4k-8k local inference windows."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    max_total_tokens: int = Field(default=4096, ge=256)
    reserve_output_tokens: int = Field(default=512, ge=64)
    scene_weight: float = Field(default=0.40, gt=0.0)
    canonical_facts_weight: float = Field(default=0.25, gt=0.0)
    memory_weight: float = Field(default=0.20, gt=0.0)
    rules_weight: float = Field(default=0.15, gt=0.0)


class ContextSectionInput(BaseModel):
    """Structured scene, chronology, deed, memory, quest & rules slices for micro-prompts."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    scene_text: str = ""
    chronology_stamp: str = ""
    setting_stamp: str = ""
    canonical_facts: tuple[str, ...] = ()
    deed_summaries: tuple[str, ...] = ()
    episodic_summaries: tuple[str, ...] = ()
    active_quest_summary: str = ""
    rules_slice: str = ""


class AssembledMicroPrompt(BaseModel):
    """Token-bounded prompt text & per-section token audit for Tier-B/Tier-C GM calls."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    prompt_text: str
    total_tokens: int = Field(ge=0)
    budget_limit: int = Field(ge=0)
    section_tokens: dict[str, int] = Field(default_factory=dict)
    truncated_sections: tuple[str, ...] = ()
    within_budget: bool = True


def _truncate_to_token_budget(text: str, token_cap: int) -> tuple[str, bool]:
    if not text or token_cap <= 0:
        return ("", bool(text))
    if estimate_tokens(text) <= token_cap:
        return (text, False)
    max_chars = max(16, (token_cap * 4) - 4)
    if len(text) <= max_chars:
        return (text, False)
    clipped = text[: max_chars - 3].rstrip() + "..."
    while estimate_tokens(clipped) > token_cap and len(clipped) > 4:
        clipped = clipped[: max(1, len(clipped) - 8)].rstrip() + "..."
    return (clipped, True)


def assemble_micro_prompt(
    sections: ContextSectionInput,
    config: ContextBudgetConfig | None = None,
) -> AssembledMicroPrompt:
    """Assemble a strictly token-bounded JIT micro-prompt using 40/25/20/15 weights."""
    cfg = config or ContextBudgetConfig()
    avail = max(64, cfg.max_total_tokens - cfg.reserve_output_tokens)
    total_w = cfg.scene_weight + cfg.canonical_facts_weight + cfg.memory_weight + cfg.rules_weight

    scene_cap = max(16, int(avail * (cfg.scene_weight / total_w)))
    facts_cap = max(16, int(avail * (cfg.canonical_facts_weight / total_w)))
    memory_cap = max(16, int(avail * (cfg.memory_weight / total_w)))
    rules_cap = max(16, avail - (scene_cap + facts_cap + memory_cap))

    stamps = "\n".join(
        s for s in (sections.chronology_stamp.strip(), sections.setting_stamp.strip()) if s
    )
    raw_scene = "\n".join(p for p in (stamps, sections.scene_text.strip()) if p)

    fact_lines = list(sections.canonical_facts)
    if sections.active_quest_summary.strip():
        fact_lines.append(f"Active Quest: {sections.active_quest_summary.strip()}")
    raw_facts = "\n".join(f"- {line}" for line in fact_lines)

    mem_lines = [*sections.deed_summaries, *sections.episodic_summaries]
    raw_memory = "\n".join(f"- {line}" for line in mem_lines)
    raw_rules = sections.rules_slice.strip()

    truncated: list[str] = []
    sec_scene, t1 = _truncate_to_token_budget(raw_scene, max(16, scene_cap - 8))
    if t1:
        truncated.append("scene")
    sec_facts, t2 = _truncate_to_token_budget(raw_facts, max(16, facts_cap - 8))
    if t2:
        truncated.append("canonical_facts")
    sec_mem, t3 = _truncate_to_token_budget(raw_memory, max(16, memory_cap - 8))
    if t3:
        truncated.append("memory")
    sec_rules, t4 = _truncate_to_token_budget(raw_rules, max(16, rules_cap - 8))
    if t4:
        truncated.append("rules")

    blocks = [
        ("SCENE", sec_scene),
        ("CANONICAL_FACTS", sec_facts),
        ("MEMORY", sec_mem),
        ("RULES", sec_rules),
    ]
    prompt_text = "\n\n".join(f"[{title}]\n{body or '(none)'}" for title, body in blocks)

    # Hard final safety clamp if wrapper headers push over avail
    if estimate_tokens(prompt_text) > avail:
        prompt_text, _ = _truncate_to_token_budget(prompt_text, avail)
        if "overall" not in truncated:
            truncated.append("overall")

    total_toks = estimate_tokens(prompt_text)
    sec_tokens = {
        "scene": estimate_tokens(sec_scene),
        "canonical_facts": estimate_tokens(sec_facts),
        "memory": estimate_tokens(sec_mem),
        "rules": estimate_tokens(sec_rules),
    }
    return AssembledMicroPrompt(
        prompt_text=prompt_text,
        total_tokens=total_toks,
        budget_limit=avail,
        section_tokens=sec_tokens,
        truncated_sections=tuple(truncated),
        within_budget=total_toks <= avail,
    )
