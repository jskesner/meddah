# Error Codes & Troubleshooting Guide

## Ruleset Validation & Linting (`LINT-*`)

| Code / Error | Cause | Fix |
| --- | --- | --- |
| `LINT-ORPHAN` (info) | A `ResolutionMechanicBlock` is not referenced by any `ActionBlock`. | Link it via `resolution_id` on an action or remove the unused resolution. |
| Graph validation error (`validate_graph`) | Dangling reference (missing `resolution_id`, unknown property in AST formula, or invalid condition/form id). | Inspect the reported key in Ruleset Studio or run `meddah validate <path>`. |
| `module_inactive:<module_id>` | A command requires a module that is currently `dormant` (missing ruleset primitives) or disabled by table policy. | Open **Modules** drawer to inspect requirements or enable the module at the next safe boundary. |
| AST syntax / forbidden call error | Formula uses unsupported syntax or disallowed calls (`eval`, `exec`, `compile`, `__import__`). | Rewrite using pure arithmetic, comparisons, conditionals, and `@property`/`@awareness` references. |

## Multiplayer & Protocol Errors

| Error | Cause | Fix |
| --- | --- | --- |
| `stale_event_seq:<expected><<current>` | A client submitted a command based on an older state sequence than the authoritative server. | Refresh the session snapshot and retry the command against the latest event sequence. |
| `PROTOCOL_MISMATCH` (`compatible: false`) | Client and server `MAJOR` protocol versions differ (e.g., `9.0` vs `1.0`). | Upgrade either client or server so both share the same `MAJOR` `protocol_version`. |
| `ruleset_mismatch: true` | Client ruleset SHA-256 hash differs from the server's active ruleset. | Allow automatic sync from `GET /api/v1/ruleset/active.rpgrules` or re-import the matching `.rpgrules`. |
| HTTP `401 Unauthorized` | Missing, expired, or rotated Bearer admin/seat token. | Reconnect with the current `admin.token`, re-approve the seat, or use your remembered `device_token`. |
| HTTP `403` / `PermissionError` | Seat role lacks permission for the requested RPC (e.g., regular `player` calling `session.rewind` or `host_player` editing another seat's flags). | Only `host`/`gm`/`co_gm` (and `host_player` for scoped ops and self `spoiler_peek_enabled`) may run operational RPCs. |

## Secrets, Storage & Recovery

- **`secrets.enc integrity check failed`**: Either the file was tampered with or `MEDDAH_SECRETS_PASSPHRASE` / `.secrets.key` does not match. Restore the matching key or recreate the vault entry via `meddah secrets set`.
- **`OS keychain encryption (Electron safeStorage) is unavailable`**: On headless Linux systems without a keyring daemon, use `meddah secrets` (`secrets.enc`) instead of Electron `safeStorage`.
- **Crash recovery / corrupted projection**: Use **Campaign Ops -> Verify WAL Recovery** (`timeline.verify_recovery`), **Resume Interrupted Session** (`session.resume_interrupted`), or restore a rolling backup zip via **Refresh Backups -> Restore Backup** (`session.restore_backup`).
- **Diagnostics**: Export a sanitized support bundle via **Campaign Ops -> Export Sanitized Diagnostics** (`system.diagnostics`) — it intentionally omits tokens, API keys, and raw secrets.

## URL Ingestion & Anti-Bot Pauses (`paused_captcha`)

Meddah never bypasses CAPTCHAs or anti-bot challenges. When a fetch pauses with `paused_captcha`:
1. **Option A**: Open the **Browser Verification Window** in Electron (HTTPS only), complete verification manually, and close the window to pass captured HTML back to the importer.
2. **Option B**: Paste saved HTML/Markdown/plain text manually into the recovery panel.
3. **Option C**: Click **Skip Blocked Page & Continue** to ingest the remaining pages.
