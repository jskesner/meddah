# Third-Party Notices

Meddah itself is licensed under the **GNU Affero General Public License v3.0 (`AGPL-3.0-only`)** — see [`LICENSE`](./LICENSE).

This project uses the following major open-source libraries and public reference documents:

## Python Backend (`backend/`)

- **Pydantic** (`MIT`): schema validation and JSON Schema generation.
- **PyYAML** (`MIT`): YAML front-matter and configuration parsing.
- **Click** (`BSD-3-Clause`): CLI utilities.
- **pytest** (`MIT`), **pytest-cov** (`MIT`), **Hypothesis** (`MPL-2.0`): unit, coverage, property, and fuzz testing.
- **Ruff** (`MIT`), **Pyright** (`MIT`), **import-linter** (`BSD-2-Clause`): formatting, linting, static type checking, and layer boundary enforcement.

## Desktop & Web Client (`desktop/`)

- **React** & **React DOM** (`MIT`): UI component model.
- **PixiJS** (`MIT`): 2.5D WebGL/Canvas VTT rendering.
- **TypeScript** (`Apache-2.0`): static typing.
- **Vite** & **@vitejs/plugin-react** (`MIT`): bundler and dev server.
- **Vitest** (`MIT`), **@testing-library/react** (`MIT`), **jsdom** (`MIT`), **axe-core** (`MPL-2.0`): automated unit and WCAG 2.2 AA accessibility testing.
- **Electron** (`MIT`): optional cross-platform desktop wrapper.

## Public Ruleset Reference Sources (`sample_rulesets/showcase/`)

See [`assets/PROVENANCE.md`](./assets/PROVENANCE.md) for detailed asset and SRD provenance records:
- **SRD 5.1** (`CC-BY-4.0`) — Wizards of the Coast (via `5e-bits/5e-database`).
- **Basic Roleplaying: Universal Game Engine (BRP UGE)** (`ORC License`) — Chaosium Inc.
- **Blades in the Dark SRD** (`CC-BY-3.0`) — John Harper / Evil Hat Productions.
