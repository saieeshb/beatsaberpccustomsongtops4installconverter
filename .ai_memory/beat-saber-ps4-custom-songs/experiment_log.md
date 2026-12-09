---
name: experiment-log
description: "Active experiment log for the CURRENT feature only (M17: Version-Agnostic Multi-Build Support — the BSD plugin + pipeline stop being hard-pinned to CUSA12878 v2.04 and read per-build IL2CPP offsets from game_profiles.json so later Beat Saber builds / other title IDs work). Per-feature rotation: when a feature concludes, archive this file into experiment_log_archive/ and open a fresh log. Experiment numbers are globally sequential across the whole project (last used: 295 in the M15 log)."
metadata:
  node_type: memory
  type: reference
---

# Experiment Log — M17: Version-Agnostic Multi-Build Support (Game Profiles)

Feature: make BSD work on Beat Saber PS4 builds other than CUSA12878 v2.04.
The plugin was hard-pinned — a compile-time `TITLE_ID` plus five absolute
IL2CPP RVAs derived from the v2.04 eboot. M17 makes the title id + offsets
data: the plugin detects the running build (param.sfo) and reads
`game_profiles.json` for its offsets; the pipeline is title+version driven and
deploys that file; a dev tool scaffolds a profile for a new build. v2.04 stays
the compiled-in default, so existing setups are unchanged.

Archived logs: `experiment_log_archive/` (the previous feature ended at Exp
295 — the M15 log,
`experiment_log_m15-lower-difficulty-generation_exp285-295_2026-10-24_to_2026-11-07.md`).


### Experiment 296: M17 — the game-profiles framework (plugin + pipeline + webapp + tool + tests) (2026-12-09)
- **User:** "make this work with later versions of beat saber as well." Scoping (AskUserQuestion):
  **all of the above** (newer CUSA12878 patches whose IL2CPP offsets shift, other title
  IDs/regions, later PC map formats) and **build the framework** (no specific later build in
  hand yet — plug real offsets in later; v2.04 stays the built-in default). No PS4 attached
  this session (plugin not compilable/hardware-testable here).
- **What pinned it to v2.04:** `src/main.cpp` `#define TITLE_ID "CUSA12878"` + five absolute
  RVAs (`0x2D35BE0` set_text, `0x2D3E1D0` SetText, `0x1D377C0` MoveNext, GOT `0x1c634e8`
  move-read / `0x1c63500` pad-read) + SceMoveData `0x18`/`0x1A`. `find_il2cpp_module_base()`
  was already version-agnostic (matches "Il2Cpp" by name). The pipeline was already partly
  data-driven (`title.id` from config).
- **The design — game profiles.** New canonical `beat_saber_deluxe/game_profiles.json`
  (schema_version, `default_profile`, `profiles` keyed `<title_id>@<version>`, one verified
  CUSA12878@2.04 entry whose offsets EQUAL the compiled defaults, plus an ignored
  `_example_template`).
- **Plugin (v0.8055 → v0.8056):** runtime title/version detection from
  `/app0/sce_sys/param.sfo` (bounds-checked SFO parser; strict `CUSA#####` validation;
  fallback to the compiled defaults); all AFR paths resolved at runtime from the detected
  title (historical path macros kept as aliases onto the globals → call sites unchanged;
  on CUSA12878 the paths are byte-identical); offsets live in `GameProfile g_profile`
  (hook-install + GOT-hijack + SceMoveData sites read it); `load_game_profile()` reads the
  deployed JSON, selects exact title+version → title → default, and **validates every RVA**
  (non-zero, < 0x8000000) before overriding — any miss keeps the compiled v2.04 defaults.
  New `enable_game_profiles` flag (default ON; OFF = pure compiled behavior); boot toast
  `N/6` → `N/7`; boot log prints detected `title@version` + applied profile.
- **Pipeline (0.5369 → 0.5370):** new `tools/game_profiles.py` (load/validate/select/offsets —
  mirrors the plugin's logic); config `title.version` (default "2.04");
  `_deploy_game_profiles_to_ps4` + `_preflight_game_profiles`; `--deploy-game-profiles`
  (also shipped by `--deploy-full`/`--deploy-features`); `enable_game_profiles` in
  `DEFAULT_FEATURES`. Forward-tolerant PC map formats: hardened `is_v2_beatmap`; new
  `KNOWN_BEATMAP_MAJORS={2,3,4}` + `beatmap_major_version` / `is_known_beatmap_version` /
  `warn_if_unknown_beatmap_version` (warns on a future v5 rather than silently mishandling).
- **Dev tool:** `development/scripts/derive_game_profile.py` — reads a dump's param.sfo
  (TITLE_ID/APP_VER), scaffolds a `<TITLE_ID>@<version>` profile with placeholder offsets +
  guidance, merges into game_profiles.json (validated), `--validate`. Explicit that the five
  IL2CPP RVAs must be found in the build's own binary (Il2CppDumper-class work; not
  auto-derivable).
- **Webapp (0.6.22 → 0.6.23):** `enable_game_profiles` synced into `KNOWN_FLAGS` (ps4.py),
  `FLAG_DESCRIPTIONS` (server.py), `FLAG_ORDER`/`FEATURE_FLAG_KEYS`/`TOAST_VERSION`→v0.8056
  (app.js), `index.html` placeholder 6/6→7/7. `features.json` carries the flag.
- **Tests:** new `tests/test_game_profiles.py` (27) — shipped JSON validates; **default
  offsets == the g_profile initializer parsed out of main.cpp** (the zero-regression guard) +
  the known v2.04 literals; selection order + leading-zero/alias matching; offset validation;
  forward-tolerant map helpers; flag sync across all five surfaces; plugin wiring. Updated the
  tests that pinned the old invariants (toast /6→/7, v0.8055→v0.8056, GOT/MOVE_DATA defines →
  g_profile fields, GAMEDATA path aliases, DEFAULT_FEATURES set). **Suite: 928 passed / 124
  skipped; ruff clean.** New C++ syntax-checked in isolation (clang++ -fsyntax-only -Wall
  -Wextra, exit 0). Could not run `test_webapp_js_syntax.py` (quickjs unbuildable here — used
  `node --check`) or `test_song_previews.py` (fsb5 unbuildable; untouched by M17).
- **Status / next:** framework complete and staged for review. NOT hardware-validated — the
  plugin wasn't compiled (no toolchain) and no non-v2.04 build was available. To support a
  specific later build: dump it, run `derive_game_profile.py`, fill the five RVAs from its
  binary, set status `unverified`, deploy, and hardware-test before marking `verified`.
