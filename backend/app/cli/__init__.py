"""Layer 4: Terminal MUD client and headless server administration CLI."""

from app.cli.campaign_store import HeadlessLibraryStore
from app.cli.gpu_and_service import install_systemd_service, render_systemd_unit, run_gpu_check
from app.cli.main import build_parser, main
from app.cli.models import (
    AdventureModuleSpec,
    AdventureNpcSpec,
    AiProviderChoice,
    CampaignMetadata,
    CheckpointSummary,
    DialogueTopicSpec,
    ExitGateSpec,
    GpuProbeReport,
    HeadlessSeatRole,
    MudTurnResult,
    QuestStageSpec,
    RoomItemSpec,
    RoomNodeSpec,
    RoomPropSpec,
    SeatRecord,
    SeatStatus,
    ServerMode,
    SessionStatusSnapshot,
    resolve_headless_secret,
)
from app.cli.mud_session import MudSessionEngine
from app.cli.server_daemon import (
    HeadlessRpcClient,
    MeddahHeadlessServer,
    WsMudClient,
    dispatch_rpc_method,
)
from app.cli.starter_adventure import (
    bootstrap_adventure_state,
    bootstrap_entities_for_ruleset,
    build_ashfall_rooms,
    build_fallback_ashfall_adventure,
    load_adventure_for_ruleset,
)

__all__ = [
    "AdventureModuleSpec",
    "AdventureNpcSpec",
    "AiProviderChoice",
    "CampaignMetadata",
    "CheckpointSummary",
    "DialogueTopicSpec",
    "ExitGateSpec",
    "GpuProbeReport",
    "HeadlessLibraryStore",
    "HeadlessRpcClient",
    "HeadlessSeatRole",
    "MeddahHeadlessServer",
    "MudSessionEngine",
    "MudTurnResult",
    "QuestStageSpec",
    "RoomItemSpec",
    "RoomNodeSpec",
    "RoomPropSpec",
    "SeatRecord",
    "SeatStatus",
    "ServerMode",
    "SessionStatusSnapshot",
    "WsMudClient",
    "bootstrap_adventure_state",
    "bootstrap_entities_for_ruleset",
    "build_ashfall_rooms",
    "build_fallback_ashfall_adventure",
    "build_parser",
    "dispatch_rpc_method",
    "install_systemd_service",
    "load_adventure_for_ruleset",
    "main",
    "render_systemd_unit",
    "resolve_headless_secret",
    "run_gpu_check",
]
