# Meddah `v0.6.0` Manual Validation & Playtest Guide

This guide walks playtesters through validating the full `v0.6.0` MVP release end-to-end across all three bundled showcase rulesets and 3-act showcase adventures, plus the GUI Adventure Module Authoring Studio, tactical 2.5D VTT, MUD terminal, multiplayer RBAC, content safety, and diagnostics.

## 1. Prerequisites & Launch Modes

### CLI Headless Server + Unified Web Client
```bash
cd backend
uv run meddah serve --host 127.0.0.1 --port 8765 --mode table --ai-provider none --serve-web-client --web-client-dir ../desktop/dist
```

### Zero-AI CLI Playthrough (`meddah attach`)
```bash
cd backend
uv run meddah attach --ruleset classic_d20_fantasy --actor-name "Rowan Vance"
uv run meddah attach --ruleset grimdark_d100_investigative --actor-name "Clara Marlowe"
uv run meddah attach --ruleset narrative_2d6_clocks --actor-name "Corvus Vale"
```

### Pre-Release Checks
- Verify local admin token is generated inside `<data_dir>/config/meddah_admin_token.secret`.
- Confirm **Tier A (Zero-AI Mode)** works with `--ai-provider none` before enabling Ollama or external LLM providers.
- Open the **Library & Server Hub** -> **Campaigns & Sessions** and verify the **Adventure Module** selector lists all three showcase modules plus any user-authored modules saved via **Adventure Module Studio**.

---

## 2. Showcase Adventure 1: *The Sunken Crypt of Ashfall* (`classic_d20_fantasy`)

- **Default PC**: **Rowan Vance** — Human-style SRD **Fighter** (Soldier background) equipped with `starter_longsword` (main hand, `1d8` slashing), `oak_shield` (off hand, `+2 AC`), `chain_mail` (torso, `AC 16` -> **AC 18 total**), `ashfall_lantern`, and `healers_kit`.
- **Companion**: **Sister Vane** (SRD **Cleric**).
- **Act Structure**: 12 rooms across `Z+1` (Collapsed Watchtower), `Z0` (Courtyard, Gatehouse, Herbarium, Ruined Chapel, Bell-Tower Cloister), and `Z-1` (Sunken Vestibule, Scriptorium Alcove, Flooded Undercroft, Drainage Cistern, Ossuary Nave, Reliquary Sanctum).

### Validation Checklist
1. Confirm **no lockpicks** appear in Rowan's starting inventory and **AC = 18** on the Character Sheet.
2. Confirm `ward_shield` is **not artificially locked** by the adventure (SRD rules govern spell preparation/slots directly).
3. Consult **Archivist Shade** in `watchtower_ruin` (`south`, `east`, `ask npc_archivist_shade about seal`) and run `search fallen_astrolabe` to verify a real **`wis_save`** (`d20_saving_throw`) is rolled.
4. **Co-Equal Route A (Combat)**: Descend `down` to `sunken_vestibule` (verify canonical **2.5D VTT map** with locked gate wall & brazier light), defeat **Crypt Warden** (`hp: 20`) with `use melee_strike npc_crypt_warden` + `second_wind` / `healing_draught`, take `crypt_vault_key`, and move `north` to `ossuary_nave`.
5. **Co-Equal Route B (Non-Combat Trial + Stealth)**: Visit `abbey_herbarium` -> `ruined_chapel` (`search chancel_lectern`, `take abbey_ledger`) -> `bell_tower_cloister` (`search penitents_font` [`religion_check`], `search iron_censer` [`con_save`], `ask npc_brother_cael about postern` -> receives `cloister_postern_key`), then descend `down` to `flooded_undercroft` (`con_save` entry hazard, `search sluice_wheel` [`athletics_check`]) -> `drainage_cistern` (`search grate_barricade` [`stealth_check`]) -> `ossuary_nave`.
6. **Act III & Endings**: Defeat **Bone Sentinel** (`hp: 22`), take `ashfall_sun_relic`, enter `reliquary_sanctum`, and verify all 3 endings:
   - *Dawn of Absolution* (`relic_rekindled` + `cael_blessing`)
   - *Ashes to Ashes* (`relic_sundered` via `use sunder_brazier`)
   - *Rekindled Vigil* (`relic_rekindled` via `use consecrated_pedestal`)
7. Check **Handouts** (`ho_solari_litany` in `liturgical_solari`), **Comms** (`#abbey-bells`), **3-Clue Matrix** (2 revelations, 3 sources each), and **Front** (`The Eclipse Tide`).

---

## 3. Showcase Adventure 2: *The Lighthouse at Devil's Reef* (`grimdark_d100_investigative`)

- **Default PC**: **Clara Marlowe** — BRP **Private Investigator** with `service_revolver`, `oilskin_coat`, `storm_lantern`, and `field_notebook`.
- **Companion**: **Dr. Arthur Blackwood** (Antiquarian).
- **Act Structure**: 12 rooms across `Z-1` (Sea-Cave Cistern, Tide Grotto, Basement Paraffin Vault), `Z0` (Storm Pier, Fog Signal House, Radio Shack, Quay Boathouse, Keeper's Cottage, Kelp Drying Shed, Lighthouse Base), `Z+1` (Watchroom Landing), and `Z+2` (Lantern Gallery Summit).

### Validation Checklist
1. Visit `fog_signal_house` (`west`) -> `search steam_whistle_valve` (`listen_roll`) -> `radio_shack` (`north`). Confirm **Operator Greaves** carries `safety_tags` (`isolation`, `cosmic_horror`), inspect `#maritime-distress` (`156.8 MHz`) comms channel, and search `marconi_transceiver` (`library_research`) for `cipher_codebook`.
2. Confirm **Handout** `ho_pelagic_tablet` uses the secret cant `pelagic_cipher` and scrambles cleanly for readers lacking proficiency.
3. Visit `keeper_cottage` (`search locked_strongbox`, `take tower_iron_key`) and `kelp_drying_shed` (`search brine_crate`, `take silver_tuning_fork`).
4. Descend to `sea_cave_cistern` (verify `witness_horror` entry hazard) -> `tide_grotto` (verify canonical **2.5D VTT map** and `npc_reef_stalker` safety tags) -> `basement_oil_vault` (`paraffin_manifold` bypass latch).
5. Ascend `lighthouse_base` -> `watchroom_landing` -> `lantern_gallery` (`Z+2`, canonical VTT map) and verify all 3 endings:
   - *Harmonic Banishment* (`use acoustic_resonator` with `silver_tuning_fork`)
   - *Quarantine of Silence* (`use beacon_log_archive` with `decoded_pelagic_rite`)
   - *Shattered Prism* (`search fresnel_lens` spending Luck via `push_investigation`)
6. Verify **Medical Smelling Salts** clears canonical BRP conditions (`shaken`, `temporary_insanity`) and restores Sanity.

---

## 4. Showcase Adventure 3: *The Clockwork Train Heist* (`narrative_2d6_clocks`)

- **Default PC**: **Corvus Vale** — FitD **Lurk** with `dark_cloak`, `grappling_hook`, and `lockpick_roll`.
- **Companion**: **Sparks** (Leech).
- **Act Structure**: 13 rooms across `Z0` (Caboose, Baggage, Sleeper, Dining, First-Class Salon, Guard Car, Vault Car, Tender Coal Car, Locomotive Cab) and `Z+1` (Caboose Roof, Baggage Roof Searchlight Deck, Dining Car Roof Skylights, Vault Roof Extraction Point).

### Validation Checklist
1. Confirm **Popcorn Spotlight** flow mode, `#party-tac` (encrypted crew channel), `#rail-dispatch`, and **2 active Fronts** (`Train Security Alert` & `Approach to Capital Tunnel`).
2. Verify **Disguise Wardrobe** exposes `dining_steward` (`Steward Thomas`) and `rail_inspector` (`Inspector Hale`) presets.
3. **Co-Equal Route A (Roofline)**: Climb `up` to `caboose_roof` (`search vent_grate`) -> `north` to `baggage_roof` (verify low-trestle `entry_hazard_action_id` and that `north` is gated until `searchlight_turret` is disabled via `tinker_action`) -> `dining_car_roof` (canonical VTT map, `dynamo_junction`).
4. **Co-Equal Route B (Interior Disguise)**: Move `north` through `baggage_car` (`steward_coat`) -> `sleeper_car` (`amber_flask`, `npc_conductor` rumor) -> `dining_car` (`master_coupler_key` & `npc_inspector`) -> `first_class_salon` (`Lord Vess`, `dispatch_telegraph`) -> `guard_car` (canonical VTT map, `npc_dragoon`).
5. **Act III & Endings**: Enter `vault_car` (canonical VTT map), crack `cipher_vault_door` for `guild_cipher_ledger`, optionally lift `stolen_payroll_bonds` from `syndicate_bond_chest`, uncouple in `tender_coal_car` or slow in `locomotive_cab`, and verify all 3 endings:
   - *The Ghost & The People's Coin* (`ledger_stolen` + `payroll_recovered`)
   - *Uncoupled Clean* (`ledger_stolen` + `vault_car_uncoupled`)
   - *Clean Extraction* (`ledger_stolen`)

---

## 5. Cross-Cutting Platform & Studio Checks

- **Adventure Module Studio (Pre-Game & Live)**:
  - Open **Library & Server Hub** -> **Adventure Module Studio**, load each showcase module, click **Run Consistency Linter**, and confirm **0 errors, 0 warnings**.
  - Clone a showcase module as a custom copy, modify a room/NPC/clue/VTT map, save, and launch a new campaign from the copy.
  - Inside a running session, open **Studios** -> **Adventure Module Studio**, click **Load Active Session**, edit a title or note, and click **Save & Apply Live**.
- **2.5D Tactical VTT**: Toggle **Tactical Grid** <-> **Macro Room Graph**, verify floor elevation tabs (`Z-1`, `Z0`, `Z+1`, `Z+2`), walls, doors, dynamic lights, cover, AoE stencils, and player FoW privacy.
- **Safety, Accessibility & Themes**: Test `/veil`, `/xcard` pause/rewind, High-Contrast mode, reduced motion, and all 6 built-in themes. Confirm keyboard navigation across tabs and hotbar slots `1–9`.
- **Multiplayer RBAC**: Connect a second browser tab as a `player` or `spectator` seat and confirm GM-gated Studio mutations, spoiler fields, and secret languages remain properly hidden/blocked.
- **Diagnostics & Recovery**: Trigger a checkpoint, test `rewind`, inspect **Session Report**, export/import a `.rpgcampaign` archive, and verify clean deterministic replay hash.
