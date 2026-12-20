# Architecture Overview

Meddah enforces a strict 5-layer dependency hierarchy verified on every pull request by `import-linter` (`backend/.importlinter`).

```text
Layer 4: app.api, app.cli             (HTTP/WS daemon, CLI, Studio service, secrets vault)
   |
Layer 3: app.multiplayer, app.vtt,    (RBAC/Lobby, FoW filter, Split-Party queues, 2.5D spatial engine,
         app.media, app.safety         GPU/Media coordinator, Safety pipeline)
   |
Layer 2: app.agents                   (LLM Router, AI GM validator, Quest/Dialogue/Mercy directors)
   |
Layer 1: app.storage, app.world_gen,  (SQLite WAL Event Store, Handouts, Chronicle FTS5, Packages,
         app.systems, app.ingestion    Multi-Scale Cosmology, Chronology, Gameplay Systems, 14-domain Probes)
   |
Layer 0: app.ruleset_vm,              (Zero-assumption AST VM, RNG streams, Flow/Reactions, Forms,
         app.mud_parser                Covert Ops, Time Skips, Module Registry, MUD Lexer/DSL)
```

## Key Architectural Invariants

1. **Event-Sourced Deterministic State**:
   - All mechanical mutations flow through `VmEvent` records validated by `app.ruleset_vm.apply_event`.
   - `CampaignEventStore` persists events in SQLite WAL mode with atomic checkpoints, rolling backups on `start_session`, parallel "What-If" timeline branches, and replay-verified projection repair.
   - `100,000` `WORLD_TIME_ADVANCED` events replay deterministically in under 5 seconds within `<1.5 GB` RSS (enforced in `backend/tests/perf/test_dod_perf_benchmarks.py`).
2. **Zero-AI First-Class Mode**:
   - `LlmRouter` short-circuits cleanly in `tier_a_none` (`AI_PROVIDER=none`) without opening any network socket.
   - Non-Tier-A turns route through `LocalLlmQueue` (single-flight coalescing), `AiFallbackRouter` (circuit breaker with automatic `advance_tick()` recovery), `UsageLedgerStore` budget enforcement, and `safety_pipeline.system_prompt_directive()`.
3. **Authoritative Multiplayer & Privacy Isolation**:
   - Clients never push authoritative state updates; forbidden keys are recursively rejected (`find_forbidden_guest_fields`).
   - WebSocket connections exchange `handshake` -> `handshake_ack` (`protocol_version` compatibility + canonical SHA-256 `ruleset_hash` mismatch detection + redacted `/api/v1/ruleset/active.rpgrules` sync).
   - Server-side filters scrub whispers, languages (`filter_message_for_listener`), disguises, awareness levels, handouts, and `host_player` spoilers per seat.
4. **Unified Desktop & Web Shell (`desktop/`)**:
   - Built with React 19, TypeScript, Vite, and a 6-layer PixiJS v8 2.5D VTT renderer with graceful jsdom fallback.
   - Electron wraps the exact same web bundle with `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`, strict CSP headers, OS keychain `safeStorage`, `printToPDF`, and a user-driven HTTPS verification window for paused URL ingestion.
   - Pydantic wire models generate `desktop/src/services/generated_schemas.ts` via `tools/generate_types.py`.
