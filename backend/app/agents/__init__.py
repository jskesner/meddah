"""Layer 2: Deterministic GM Director, Dialogue Broker, Stunts, Solo Oracle & Deed Ledger."""

from app.agents.canonical_deed_ledger import (
    MODULE_MANIFEST as CANONICAL_DEED_LEDGER_MANIFEST,
)
from app.agents.canonical_deed_ledger import (
    CanonicalDeedLedger,
)
from app.agents.contracts import (
    CoGmAutomationMode,
    CoGmDomain,
    DeedFact,
    DeedValence,
    DialogueOutcomeSpec,
    DialogueReplyResult,
    DialogueSocialAction,
    DialogueTopicChip,
    DirectorTurnResponse,
    DispositionTier,
    EpisodicMemorySummary,
    MeaningRollResult,
    MemoryProvenance,
    MemoryTier,
    NpcDialogueProfile,
    NpcKnowledgeEntry,
    OracleFateResult,
    OracleFateVerdict,
    OracleOdds,
    RollPromptProposal,
    StuntOutcomeKind,
    StuntResolutionResult,
    TacticalActionScore,
)
from app.agents.deterministic_dialogue_broker import (
    MODULE_MANIFEST as DETERMINISTIC_DIALOGUE_MANIFEST,
)
from app.agents.deterministic_dialogue_broker import (
    DeterministicDialogueBroker,
    disposition_tier_for_score,
)
from app.agents.deterministic_gm_director import (
    MODULE_MANIFEST as DETERMINISTIC_GM_DIRECTOR_MANIFEST,
)
from app.agents.deterministic_gm_director import (
    DeterministicGmDirector,
    roll_fate_oracle,
    roll_meaning_table,
    score_tactical_actions,
)
from app.agents.improvised_stunt_resolver import (
    MODULE_MANIFEST as IMPROVISED_STUNT_MANIFEST,
)
from app.agents.improvised_stunt_resolver import (
    match_freeform_intent,
    resolve_improvised_stunt,
)

AGENTS_PHASE4A_MODULE_MANIFESTS = (
    CANONICAL_DEED_LEDGER_MANIFEST,
    DETERMINISTIC_DIALOGUE_MANIFEST,
    IMPROVISED_STUNT_MANIFEST,
    DETERMINISTIC_GM_DIRECTOR_MANIFEST,
)

__all__ = [
    "AGENTS_PHASE4A_MODULE_MANIFESTS",
    "CANONICAL_DEED_LEDGER_MANIFEST",
    "DETERMINISTIC_DIALOGUE_MANIFEST",
    "DETERMINISTIC_GM_DIRECTOR_MANIFEST",
    "IMPROVISED_STUNT_MANIFEST",
    "CanonicalDeedLedger",
    "CoGmAutomationMode",
    "CoGmDomain",
    "DeedFact",
    "DeedValence",
    "DeterministicDialogueBroker",
    "DeterministicGmDirector",
    "DialogueOutcomeSpec",
    "DialogueReplyResult",
    "DialogueSocialAction",
    "DialogueTopicChip",
    "DirectorTurnResponse",
    "DispositionTier",
    "EpisodicMemorySummary",
    "MeaningRollResult",
    "MemoryProvenance",
    "MemoryTier",
    "NpcDialogueProfile",
    "NpcKnowledgeEntry",
    "OracleFateResult",
    "OracleFateVerdict",
    "OracleOdds",
    "RollPromptProposal",
    "StuntOutcomeKind",
    "StuntResolutionResult",
    "TacticalActionScore",
    "disposition_tier_for_score",
    "match_freeform_intent",
    "resolve_improvised_stunt",
    "roll_fate_oracle",
    "roll_meaning_table",
    "score_tactical_actions",
]
