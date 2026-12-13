"""Generate authoritative JSON Schemas from backend Pydantic models."""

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
)
from app.ruleset_vm import (  # noqa: E402
    AdvancementGraphSpec,
    CovertOpsConfigBlock,
    DisguisePreset,
    FormBlock,
    InventoryGraphState,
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
    HandoutBlock,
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
    "chronology": ChronologySnapshot,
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
    "staging_job": IngestionStagingJob,
    "time_skip": TimeSkipProposal,
    "usage_ledger": UsageLedgerEntry,
    "world_template": WorldTemplate,
}


def render_schema(model: type[BaseModel]) -> str:
    """Serialize a Pydantic model into deterministic formatted JSON Schema text."""
    return json.dumps(model.model_json_schema(), indent=2, sort_keys=True) + "\n"


def sync_schemas(schemas_dir: Path, check_only: bool) -> list[str]:
    """Write JSON schema files or verify existing files match Pydantic models."""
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
    return errors


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for JSON Schema generation and staleness verification."""
    parser = argparse.ArgumentParser(description="Generate or verify JSON Schemas from Pydantic.")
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
    args = parser.parse_args(argv)
    errors = sync_schemas(args.schemas_dir.resolve(), check_only=args.check)
    for err in errors:
        print(err, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
