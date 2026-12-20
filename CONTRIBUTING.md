# Contributing to Meddah

Welcome! Please read the full contribution standards in [`docs/CONTRIBUTING.md`](./docs/CONTRIBUTING.md) and architecture guidelines in [`docs/architecture.md`](./docs/architecture.md) before opening a pull request.

## Quick Summary

1. **Golden Rule #1 (Zero-Assumption Agnosticism)**: Keep engine core (`backend/app/ruleset_vm/`) free of system-specific jargon (`HP`, `AC`, `d20`, `Spell Slot`).
2. **Golden Rule #2 (Zero-AI First-Class)**: Every feature must work with `AI_PROVIDER=none` and pass `pytest -m zero_ai`.
3. **Golden Rule #4 (Modularity & RAW Defaults)**: Optional modules stay `dormant` when primitives are absent and ship with RAW defaults.
4. **Conventional Commits**: Use `feat`, `fix`, `refactor`, `perf`, `test`, `docs`, `chore`, or `ci` with subsystem scopes.
5. **License**: Contributions are licensed under **`AGPL-3.0-only`** (`LICENSE`).
