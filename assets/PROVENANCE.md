# Bundled Sample Ruleset & Asset Provenance

All sample rulesets and fixtures bundled with **Meddah: The Universal Story Engine** follow open-source / open-content licensing rules per **ADR-0107**. Core engine code (`backend/app/`) remains strictly agnostic under **AGPL-3.0-only** and contains **zero** embedded game content or trademarked terms.

All 3 showcase rulesets (`sample_rulesets/showcase/`) are generated and verified via [ingest_showcase_srds.py](../tools/ingest_showcase_srds.py) (`--live` / `--verify-offline`) with per-file SHA-256 provenance manifests stored in each ruleset's `provenance.json`.

---

## 1. Showcase Rulesets (`sample_rulesets/showcase/`)

| Package ID | Name | Origin & Attribution | Compendium | License |
| :--- | :--- | :--- | :--- | :--- |
| `classic_d20_fantasy` | Classic d20 Fantasy (SRD 5.1) | Ingested from System Reference Document 5.1 (5e-bits 2014 JSON SRD database). | 745 entries | **CC-BY-4.0** |
| `grimdark_d100_investigative` | Grimdark d100 Investigative (BRP ORC) | Ingested from Basic Roleplaying: Universal Game Engine SRD (ORC Edition). | 350 entries | **ORC License** |
| `narrative_2d6_clocks` | Forged in the Dark (Blades SRD) | Ingested from Blades in the Dark System Reference Document. | 273 entries | **CC-BY-3.0** |

### Open-Content Attribution & Provenance Notices

- **System Reference Document 5.1 (`classic_d20_fantasy`, CC-BY-4.0)**:
  > This work includes material taken from the System Reference Document 5.1 ("SRD 5.1") by Wizards of the Coast LLC and available at https://dnd.wizards.com/resources/systems-reference-document. The SRD 5.1 is licensed under the Creative Commons Attribution 4.0 International License available at https://creativecommons.org/licenses/by/4.0/legalcode.
  - Sources (`https://raw.githubusercontent.com/5e-bits/5e-database/main/src/2014/en/`):
    - `5e-SRD-Ability-Scores.json` (5,372 bytes, SHA-256 `23f08ea89e30f3d4e1cab80b3f57b61188b7894fbcab3b583177b66e9711e090`)
    - `5e-SRD-Classes.json` (150,567 bytes, SHA-256 `2c2795733d45db10758f1c62cad28ffdb1e44159d49a0669bd2dcd606ab6fcfc`)
    - `5e-SRD-Conditions.json` (7,127 bytes, SHA-256 `e2c8d211a4f72722c3490217aea948e78c5235c2d51d3c08a4fd3e9d3cd4468f`)
    - `5e-SRD-Equipment.json` (177,080 bytes, SHA-256 `aa5e99e4dad50143467568a3de653d53d1d39c2c2aa6ac74b172f457f6315ac1`)
    - `5e-SRD-Monsters.json` (1,340,631 bytes, SHA-256 `cbf1b6d0a94f6e13afd1480d647d288c61ba0ddc3d3a7842d1501852dc954237`)
    - `5e-SRD-Rule-Sections.json` (196,655 bytes, SHA-256 `b4505c615573cb2b3e962e1f501dde239c58a08a3f23e5c735c6151eb26e3d78`)
    - `5e-SRD-Skills.json` (9,566 bytes, SHA-256 `09f42a2d3e3d952fc2654387bf1a56dee7f02a326a68a8bc167bd562b0f1e0d9`)
    - `5e-SRD-Spells.json` (611,119 bytes, SHA-256 `abebe7d860ec32985b804e087ecd3986145b1b772fa0c2e43cce9964b382f2ae`)
    - `5e-SRD-Subclasses.json` (54,190 bytes, SHA-256 `b3502390228ffd15c9043f6b5f25d365a9935e12056debccc2e2749e3d6c3ab1`)

- **Basic Roleplaying: Universal Game Engine SRD (`grimdark_d100_investigative`, ORC License)**:
  > This product includes material from Basic Roleplaying: Universal Game Engine SRD (ORC Edition) published by Chaosium Inc., licensed under the ORC License (https://paizo.com/orclicense).
  - Source: `https://raw.githubusercontent.com/raleel/basic-roleplaying-UGE/main/BRP%20UGE%20ORC.md` (1,428,551 bytes, SHA-256 `eb2449b81bebfa1530bbc716916e84f18d26cc6118f3111fee6603d2d24e32e7`)

- **Blades in the Dark SRD (`narrative_2d6_clocks`, CC-BY-3.0)**:
  > This work is based on Blades in the Dark (found at http://www.bladesinthedark.com/), product of One Seven Design, developed and authored by John Harper, and licensed for our use under the Creative Commons Attribution 3.0 Unported license (http://creativecommons.org/licenses/by/3.0/).
  - Source: `https://raw.githubusercontent.com/amazingrando/blades-in-the-dark-srd-content/main/Blades-in-the-Dark-SRD.md` (199,316 bytes, SHA-256 `25a43a32ebccee0d5708ac6c0021c2755f9701b6d3ad8eb5241bb46785f47cfd`)

---

## 2. Minimal Conformance Fixtures (`sample_rulesets/conformance/`)

| Package ID | Name | Origin & Attribution | License |
| :--- | :--- | :--- | :--- |
| `dice_pool_successes` | Dice Pool Successes & Glitch | Original Nd6 hit-counting and strict glitch-ratio conformance fixture created for Meddah. | **CC0-1.0** |
| `step_symbol_dice` | Step-Dice & Symbol Faces | Original exploding step-die + wild die + face-symbol mapping conformance fixture created for Meddah. | **CC0-1.0** |
| `resource_wager_card_draw` | Fate Deck & Momentum Wager | Original 54-card deck (draw without replacement) and resource-wager conformance fixture created for Meddah. | **CC0-1.0** |
| `rules_light_narrative` | Rules-Light Tag Narrative | Original zero-stat, zero-pool, tag- and condition-driven conformance fixture created for Meddah. | **CC0-1.0** |
