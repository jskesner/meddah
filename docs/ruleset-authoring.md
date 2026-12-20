# Ruleset Authoring Guide (`.rpgrules`)

Meddah is a zero-assumption Universal Story Engine (Golden Rule #1). No game system is hardcoded inside the engine core: attributes, resource pools, dice/card/coin randomizers, conditions, actions, forms, covert operations, character creation graphs, and advancement tracks are all defined declaratively in validated `.rpgrules` packages (`ruleset.json` plus optional companion JSON/YAML blocks and redacted compendium catalogs).

## Package Layout

```text
my_ruleset/
  ruleset.json         # RulesetSchema (manifest, properties, pools, resolutions, actions, conditions)
  creation.json        # Optional CreationGraphSpec (point-buy, array, random roll, package, lifepath)
  advancement.json     # Optional AdvancementGraphSpec (level-up, XP store, skill ticks, triggers, training)
  compendium.json      # Optional FTS5-indexed reference entries (redacted on export by default)
```

## Core Schema Sections (`RulesetSchema`)

- **`manifest`**: `package_id`, `package_type: "ruleset"`, `name`, `version`, `description`, `declared_primitives` (drives §1.0 automatic dormancy).
- **`properties`**: scalar or formula-derived entity attributes (`int`, `float`, `str`, `bool`). Derived formulas compile with Meddah's safe recursive-descent AST evaluator — `eval`, `exec`, `compile`, and `__import__` are strictly forbidden.
- **`resource_pools`**: bounded gauges (`default_current`, `min_value`, `max_formula`, optional `track_segments` for narrative clocks).
- **`resolutions`**: reusable check mechanics supporting all 7 randomizer paradigms:
  - `dice_formula` (e.g., `1d20`, `2d6`, `1d100`)
  - `dice_pool` (keep/threshold success counting)
  - `step_dice` (die-step escalation/de-escalation)
  - `coin_flip` (first-class seeded coin randomizer)
  - `card_deck` (seeded deck draw/discard)
  - `resource_wager` (spend-to-commit bidding)
  - `none` (deterministic/narrative outcome)
- **`actions`**: player and NPC capabilities linked to `resolution_id`, `category`, `cost`, `requires_target`, `effects`, `tags`, and optional reaction triggers.
- **`conditions`**: status effects with duration/stack rules and AST modifiers.
- **`forms`**: alternate character shapes (`FormBlock`) supporting `replace_all`, `replace_subset`, and `delta_overlay` property modes plus gear/aura suppression.
- **`covert_ops`**: opt-in 3-pillar stealth, theft, and disguise configuration (`CovertOpsConfigBlock`) that interprets your ruleset's own mechanics without inventing hidden rules.

## Authoring & Validation Workflow

1. **Validate locally**:
   ```bash
   meddah validate ./my_ruleset/ruleset.json
   ```
   Checks Pydantic schema conformance, `validate_graph()` referential integrity, static AST/orphan diagnostics (`LINT-*`), and the 14-domain semantic lifecycle probes.
2. **Ingest public SRDs or rulebooks**:
   - Use **Ruleset Studio -> Ingestion Workbench** in the Electron/Web client or `meddah ruleset ingest <file-or-url>`.
   - Review every extracted block side-by-side in the **Diff Workbench** before committing.
   - Verify `.rpgrules` archives import cleanly through `package.stage_import_ruleset` with Zip-Slip and symlink hardening.
3. **Simulate balance before shipping**:
   - Run the deterministic **Balance Simulator** (probability curves + Monte Carlo TTK/deadlock checks) inside Ruleset Studio.
   - Verify your ruleset works with `AI_PROVIDER=none` (Golden Rule #2).

## Golden Rule #1 Checklist

- Keep core engine code free of game-specific jargon; express terms inside your `.rpgrules` data.
- Declare only the primitives your ruleset actually uses so unrelated optional modules (e.g., Tactical VTT, Rest/Downtime, Advancement) stay cleanly `dormant`.
- Use named seeded RNG streams instead of wall-clock randomness so every session replays deterministically.
