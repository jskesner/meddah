"""Generate authoritative JSON Schemas & TypeScript wire interfaces from Pydantic models."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic import BaseModel

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_ROOT = REPO_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.agents import (  # noqa: E402
    DeedFact,
    GmDifficultyConfig,
    MysteryClueMatrix,
    NpcDialogueProfile,
    OracleFateResult,
    PromptTemplateSpec,
    QuestGraph,
    RollPromptProposal,
)
from app.ingestion import (  # noqa: E402
    IngestionStagingJob,
    ProbeDomainResult,
    StagingBlockProposal,
)
from app.media import (  # noqa: E402
    AudioDirectorCue,
    GpuAllocationPlan,
)
from app.mud_parser import (  # noqa: E402
    CommunicationMediumBlock,
    CustomEmoteBlock,
    CustomMudCommandBlock,
    LanguageBlock,
)
from app.multiplayer import (  # noqa: E402
    FilteredSeatStateView,
    HandshakeResponse,
    SeatRecord,
    WaitingRoomRequest,
)
from app.ruleset_vm import (  # noqa: E402
    AdvancementGraphSpec,
    CovertOpsConfigBlock,
    DisguisePreset,
    FormBlock,
    InventoryGraphState,
    ModuleOverrideEvent,
    ModuleStatusSnapshot,
    PackageManifest,
    RulesetSchema,
    TimeSkipProposal,
    VmEvent,
)
from app.safety import (  # noqa: E402
    AccessibilityProfile,
    AnonymousSessionSafetyContract,
)
from app.storage import (  # noqa: E402
    ChronicleLogEntry,
    CodexEntry,
    HandoutBlock,
    JournalEntry,
    PortableCharacterPayload,
    UsageLedgerEntry,
)
from app.vtt import (  # noqa: E402
    SpatialSceneMap,
)
from app.world_gen import (  # noqa: E402
    ChronologySnapshot,
    FactionClockSpec,
    MultiFloorDungeonGraph,
    WorldTemplate,
)

SCHEMA_MODELS: dict[str, type[BaseModel]] = {
    "accessibility_profile": AccessibilityProfile,
    "advancement": AdvancementGraphSpec,
    "audio_director_cue": AudioDirectorCue,
    "chronicle_log_entry": ChronicleLogEntry,
    "chronology": ChronologySnapshot,
    "codex_entry": CodexEntry,
    "comms_medium": CommunicationMediumBlock,
    "covert_ops": CovertOpsConfigBlock,
    "custom_command": CustomMudCommandBlock,
    "custom_emote": CustomEmoteBlock,
    "deed_fact": DeedFact,
    "dialogue_profile": NpcDialogueProfile,
    "disguise_preset": DisguisePreset,
    "event": VmEvent,
    "faction_clock": FactionClockSpec,
    "filtered_seat_view": FilteredSeatStateView,
    "form": FormBlock,
    "gm_difficulty_config": GmDifficultyConfig,
    "gpu_allocation_plan": GpuAllocationPlan,
    "handout": HandoutBlock,
    "inventory": InventoryGraphState,
    "journal_entry": JournalEntry,
    "language": LanguageBlock,
    "manifest": PackageManifest,
    "multi_floor_dungeon": MultiFloorDungeonGraph,
    "multiplayer_handshake": HandshakeResponse,
    "mystery_clue_matrix": MysteryClueMatrix,
    "oracle_result": OracleFateResult,
    "portable_character": PortableCharacterPayload,
    "probe_result": ProbeDomainResult,
    "prompt_template": PromptTemplateSpec,
    "quest_graph": QuestGraph,
    "roll_prompt": RollPromptProposal,
    "ruleset": RulesetSchema,
    "safety_contract": AnonymousSessionSafetyContract,
    "seat_record": SeatRecord,
    "spatial_scene_map": SpatialSceneMap,
    "staging_block_proposal": StagingBlockProposal,
    "staging_job": IngestionStagingJob,
    "time_skip": TimeSkipProposal,
    "usage_ledger": UsageLedgerEntry,
    "waiting_room_request": WaitingRoomRequest,
    "world_template": WorldTemplate,
}

TS_WIRE_MODELS: dict[str, type[BaseModel]] = {
    "GeneratedChronicleLogEntry": ChronicleLogEntry,
    "GeneratedCodexEntry": CodexEntry,
    "GeneratedGmDifficultyConfig": GmDifficultyConfig,
    "GeneratedHandoutBlock": HandoutBlock,
    "GeneratedJournalEntry": JournalEntry,
    "GeneratedModuleOverrideEvent": ModuleOverrideEvent,
    "GeneratedModuleStatusSnapshot": ModuleStatusSnapshot,
    "GeneratedPromptTemplateSpec": PromptTemplateSpec,
    "GeneratedSeatRecord": SeatRecord,
    "GeneratedStagingBlockProposal": StagingBlockProposal,
    "GeneratedWaitingRoomRequest": WaitingRoomRequest,
}


def _schema_to_ts(node: object, defs: dict[str, object]) -> str:
    if not isinstance(node, dict):
        return "unknown"
    if "$ref" in node:
        ref = str(node["$ref"]).split("/")[-1]
        if ref in defs:
            return _schema_to_ts(defs[ref], defs)
        return "unknown"
    if "const" in node:
        return json.dumps(node["const"])
    if "enum" in node and isinstance(node["enum"], list):
        return " | ".join(json.dumps(v) for v in node["enum"])
    if "anyOf" in node and isinstance(node["anyOf"], list):
        parts = [_schema_to_ts(item, defs) for item in node["anyOf"]]
        deduped = list(dict.fromkeys(parts))
        return " | ".join(deduped)
    raw_type = node.get("type")
    if raw_type == "string":
        return "string"
    if raw_type in {"integer", "number"}:
        return "number"
    if raw_type == "boolean":
        return "boolean"
    if raw_type == "null":
        return "null"
    if raw_type == "array":
        items = node.get("items")
        elem = _schema_to_ts(items, defs) if items else "unknown"
        if " | " in elem:
            return f"Array<{elem}>"
        return f"{elem}[]"
    if raw_type == "object":
        add_props = node.get("additionalProperties")
        if isinstance(add_props, dict):
            val_t = _schema_to_ts(add_props, defs)
            return f"Record<string, {val_t}>"
        props = node.get("properties")
        if isinstance(props, dict) and props:
            req = set(node.get("required", []))
            fields = [
                f"  {k}{'' if k in req else '?'}: {_schema_to_ts(v, defs)};"
                for k, v in sorted(props.items())
            ]
            return "{\n" + "\n".join(fields) + "\n}"
        return "Record<string, unknown>"
    return "unknown"


def render_ts_schemas() -> str:
    """Render deterministic TypeScript wire interfaces from Pydantic JSON schemas."""
    lines: list[str] = [
        "// Auto-generated by tools/generate_types.py. Do NOT edit manually.",
        "",
    ]
    for ts_name, model in sorted(TS_WIRE_MODELS.items()):
        schema = model.model_json_schema()
        defs = schema.get("$defs", {})
        if not isinstance(defs, dict):
            defs = {}
        props = schema.get("properties", {})
        required = set(schema.get("required", []))
        lines.append(f"export interface {ts_name} {{")
        if isinstance(props, dict):
            for field_name in sorted(props):
                ts_type = _schema_to_ts(props[field_name], defs)
                opt = "" if field_name in required else "?"
                lines.append(f"  {field_name}{opt}: {ts_type};")
        lines.append("}")
        lines.append("")
    return "\n".join(lines)


def render_schema(model: type[BaseModel]) -> str:
    """Serialize a Pydantic model into deterministic formatted JSON Schema text."""
    return json.dumps(model.model_json_schema(), indent=2, sort_keys=True) + "\n"


def sync_schemas(
    schemas_dir: Path,
    check_only: bool,
    *,
    ts_out: Path | None = None,
) -> list[str]:
    """Write JSON schema files & TypeScript wire types or verify existing files match."""
    errors: list[str] = []
    if not check_only:
        schemas_dir.mkdir(parents=True, exist_ok=True)

    for name, model in sorted(SCHEMA_MODELS.items()):
        target = schemas_dir / f"{name}.schema.json"
        expected = render_schema(model)
        if check_only:
            if not target.is_file():
                errors.append(f"Missing generated schema: {target}")
                continue
            actual = target.read_text(encoding="utf-8")
            if actual != expected:
                errors.append(f"Stale schema file: {target} (run tools/generate_types.py)")
        else:
            target.write_text(expected, encoding="utf-8")

    if ts_out is not None:
        expected_ts = render_ts_schemas()
        if check_only:
            if not ts_out.is_file():
                errors.append(f"Missing generated TypeScript schemas: {ts_out}")
            elif ts_out.read_text(encoding="utf-8") != expected_ts:
                errors.append(f"Stale TypeScript schemas: {ts_out} (run tools/generate_types.py)")
        else:
            ts_out.parent.mkdir(parents=True, exist_ok=True)
            ts_out.write_text(expected_ts, encoding="utf-8")
    return errors


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for JSON Schema and TypeScript wire schema generation."""
    parser = argparse.ArgumentParser(description="Generate or verify JSON & TS Schemas.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify schemas are up to date without writing files.",
    )
    parser.add_argument(
        "--schemas-dir",
        type=Path,
        default=REPO_ROOT / "schemas",
        help="Destination directory for .schema.json files.",
    )
    parser.add_argument(
        "--ts-out",
        type=Path,
        default=REPO_ROOT / "desktop" / "src" / "services" / "generated_schemas.ts",
        help="Destination path for generated TypeScript interfaces.",
    )
    args = parser.parse_args(argv)
    errors = sync_schemas(
        args.schemas_dir.resolve(),
        check_only=args.check,
        ts_out=args.ts_out.resolve(),
    )
    for err in errors:
        print(err, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
