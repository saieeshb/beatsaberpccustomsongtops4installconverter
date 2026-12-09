# Session Transcript — M17: Version-Agnostic Multi-Build Support (Game Profiles)

**Date:** 2026-12-09
**Feature/Milestone:** M17 — make the BSD plugin + pipeline work with later Beat Saber
builds (newer CUSA12878 patches, other title IDs/regions) instead of being hard-pinned
to CUSA12878 v2.04.
**Experiment range:** Exp 296+ (previous feature M15 ended at Exp 295).

---

## 1. User request

> "make this work with later versions of beat saber as well"

### Scoping questions asked (AskUserQuestion)
1. **Which "later version"?** → **All of the above** — newer CUSA12878 patches (IL2CPP
   offsets shift), other title IDs/regions (plugin hard-codes CUSA12878), and later PC
   map formats (pipeline side). Make the whole system version-agnostic via config.
2. **Do you have a later build to derive real offsets from?** → **Build the framework
   (no build yet)** — plugin reads a per-version offset profile at runtime with v2.04 as
   the built-in default; document/tool the offset-derivation process so new builds plug
   in by config without recompiling.

---

## 2. Investigation / findings (what pins the project to v2.04)

- **Plugin (`beat_saber_deluxe/src/main.cpp`)** is hard-pinned:
  - `#define TITLE_ID "CUSA12878"` — used in compile-time path concatenation for LOG,
    redirects.json, features.json, song_metadata.json, game_data_* paths, and `ensure_dir`.
  - Five absolute IL2CPP RVAs derived from the v2.04 eboot, applied as `il2cpp_base + X`:
    - `0x2D35BE0` — TMP_Text set_text (virtual, slot 66)
    - `0x2D3E1D0` — TMP_Text SetText (non-virtual)
    - `0x1D377C0` — MoveNext (the song name/artist metadata hook; the important one)
    - GOT slot `0x1c634e8` — sceMoveReadStateRecent (hotkey primary)
    - GOT slot `0x1c63500` — scePadRead (hotkey secondary)
  - Struct offsets `0x18`/`0x1A` (SceMoveData button/trigger).
  - `find_il2cpp_module_base()` is ALREADY version-agnostic (matches by "Il2Cpp" module
    name), so only the numeric offsets + title ID are the blockers.
  - `/app0/` is confirmed readable in-process (game-data extractor reads `/app0/` and
    `/archive/mount/point/`), so `/app0/sce_sys/param.sfo` is a valid source for runtime
    title-ID + app-version detection.
- **Pipeline (`tools/full_custom_song_pipeline.py`)** is already partly data-driven:
  `title.id` comes from config (default `"CUSA12878"`); ~15 call sites read it. No
  `version` field and no offset/profile concept yet.
- **Feature-flag sync surface** (CLAUDE.md rule — must stay in sync): `features.json`,
  plugin `g_feature_*` + `load_features()` + boot toast (`N/6`), pipeline
  `DEFAULT_FEATURES`, webapp `KNOWN_FLAGS`/`DEFAULTS_TRUE` (adapters/ps4.py),
  `FLAG_ORDER`/`FEATURE_FLAG_KEYS`/`TOAST_VERSION` (static/app.js), `index.html`
  toast placeholder, `FLAG_DESCRIPTIONS` (server.py).
- **Experiment log** active feature = M15 (Exp 285–295, 2026-10-24 → 2026-11-07), marked
  done. Next experiment number = **296**. Roadmap: M16 is taken ("Custom Album From
  Scratch"), so this milestone = **M17**.

### Environment note
This is a cloud session with **no PS4 attached** — the plugin cannot be hardware-tested
here. Design rule followed: **zero regression for the existing CUSA12878 v2.04 case** —
when no `game_profiles.json` is deployed (or the flag is off, or detection returns
CUSA12878), the plugin uses compiled-in v2.04 constants that are byte-identical to the
current build. Python/pipeline/webapp changes ARE testable here via pytest.

---

## 3. Design

**Game Profiles**: a single JSON source of truth (`beat_saber_deluxe/game_profiles.json`)
describing each supported build — title_id, game_version, aliases, description, status,
the IL2CPP offsets, and struct offsets. Keyed `<title_id>@<version>`.

- **Plugin**: new `enable_game_profiles` flag (default ON). At `module_start`, detect
  title/version from param.sfo (validated; fallback CUSA12878/""). Build AFR paths at
  runtime from the detected title. A `GameProfile` struct holds offsets, initialised to
  the compiled v2.04 defaults; `load_game_profile()` reads
  `<afr>/<title>/game_profiles.json`, selects the profile matching title+version →
  title → default_profile, and overrides the struct. Missing file / flag off / no match
  → compiled defaults (= today). Hook-install + GOT-hijack sites read the struct fields.
- **Pipeline**: config gains `title.version`; `game_profiles.json` is loaded/validated,
  the active profile selected (`--game-profile` or title+version), and deployed to the
  AFR path (`--deploy-game-profiles`, wired into `--deploy-full`/`--deploy-features`).
  Map-version parsing made forward-tolerant.
- **Dev tool**: `development/scripts/derive_game_profile.py` — reads a dump's param.sfo
  for title+version, emits a profile template + guidance, and merges/validates a completed
  profile into game_profiles.json.
- **Tests**: `tests/test_game_profiles.py` (+ fix existing flag-set/count tests).

---

## 4. Work log (updated as the session proceeds)

### Baseline
- Installed test deps (pytest, UnityPy, numpy, soundfile, fastapi, uvicorn, httpx,
  python-multipart, ruff, bs4/lxml/requests). `quickjs` + `fsb5` won't build in this
  container (Debian-patched setuptools `install_layout` conflict) → `test_webapp_js_syntax.py`
  and `test_song_previews.py` can't run here. Used `node --check` for app.js instead.
- Baseline suite (excluding those 2): **901 passed, 124 skipped**.
- No PS4 toolchain here (`OO_PS4_TOOLCHAIN` empty) → the `.prx` can't be compiled/hardware-
  tested. Mitigation: syntax-checked the new C++ in isolation with stubs (clang++ -std=c++17
  -fsyntax-only -Wall -Wextra → exit 0).

### Step 1 — game_profiles.json (done)
Created `beat_saber_deluxe/game_profiles.json` (schema_version 1, default_profile
`CUSA12878@2.04`, one verified profile with the real v2.04 offsets, plus a documented
`_example_template`). Keys beginning with `_` are never selected.

### Step 2 — plugin main.cpp (done; v0.8055 → v0.8056)
- New runtime globals for title id / version / all AFR paths, initialised to the compiled
  CUSA12878 strings; historical path macros (`LOG_PATH`/`CONFIG_PATH`/`FEATURES_PATH`/
  `METADATA_PATH`/`GAMEDATA_*`) kept as **aliases** onto the globals, so every call site is
  unchanged.
- `GameProfile g_profile` holds the offsets, defaulting to the v2.04 values; the hook-install
  (`il2cpp_base + g_profile.*`), GOT-hijack, and SceMoveData sites now read from it.
- `detect_game_build()` parses `/app0/sce_sys/param.sfo` (bounds-checked) for TITLE_ID +
  APP_VER; `resolve_paths()` rebuilds the AFR paths; `load_game_profile()` reads
  `game_profiles.json`, selects by title+version → title → default_profile, VALIDATES every
  RVA (non-zero, < 0x8000000), and only then overrides — any miss keeps compiled defaults.
- New `enable_game_profiles` flag (default ON): parsed in `load_features`, added to the
  feature log line + boot toast (`N/6` → `N/7`). module_start now: detect → resolve →
  ensure_dir → … → load_features → load_game_profile.
- Zero-regression argument: on CUSA12878 the resolved paths equal the old constants and the
  shipped profile's offsets equal the compiled defaults, so applying it is a no-op; flag OFF
  forces pure compiled behavior.

### Step 3 — pipeline (done; VERSION bump deferred to docs step)
- `tools/game_profiles.py` (new): pure loader/validator/selector — same selection order +
  offset validation as the plugin. Sanity-checked: validate clean, selection + offsets match
  the plugin defaults, title-only + default fallbacks resolve to CUSA12878@2.04.
- `DEFAULT_FEATURES` gained `enable_game_profiles: True`; default config `title` gained
  `version: "2.04"`; example config documents it.
- Deploy machinery mirrors features: `_get_local/_get_remote_game_profiles_path`,
  `_preflight_game_profiles` (validates + warns on title-only/default fallback),
  `_deploy_game_profiles_to_ps4`. New `--deploy-game-profiles` flag; `--deploy-full` and the
  features-deploy step both ship game_profiles.json.
- Forward-tolerant PC map formats: `is_v2_beatmap` hardened with str(); new
  `KNOWN_BEATMAP_MAJORS={2,3,4}`, `beatmap_major_version`, `is_known_beatmap_version`,
  `warn_if_unknown_beatmap_version` (warns, doesn't fail, on a future v5+); warning wired at
  the per-song conversion site.
- Smoke-tested: pipeline imports, `--help` shows the flag, title.version flows through
  load_config.

### Step 4 — webapp flag sync + derive tool (done)
- Synced `enable_game_profiles`: `KNOWN_FLAGS` (ps4.py → DEFAULTS_TRUE derives it),
  `FLAG_ORDER` + `FEATURE_FLAG_KEYS` + `TOAST_VERSION` v0.8055→v0.8056 (app.js),
  `index.html` toast placeholder 6/6→7/7, `FLAG_DESCRIPTIONS` (server.py — a test asserts
  every KNOWN_FLAG has one). `node --check app.js` passes.
- `development/scripts/derive_game_profile.py` (new): parses a build's param.sfo
  (TITLE_ID/APP_VER), scaffolds a `<TITLE_ID>@<version>` profile with placeholder offsets +
  guidance, merges into game_profiles.json (validated), and `--validate`. It is explicit
  that the five IL2CPP RVAs must be found in the build's own binary (can't be auto-derived).
  Smoke-tested with a synthetic param.sfo: detect, scaffold, --merge --dry-run (valid),
  --validate (repo file valid).

### Step 5 — tests (done; 928 passed / 124 skipped, ruff clean)
- New `tests/test_game_profiles.py` (27 tests): shipped JSON parses+validates; default
  profile verified + is CUSA12878@2.04; **JSON default offsets == the g_profile initializer
  parsed out of main.cpp** (the zero-regression guard) and == the known v2.04 literals;
  selection order (exact → title-only → default) + leading-zero normalization + aliases;
  offset parse/validate (zero/out-of-range/missing rejected; template allowed); forward-
  tolerant beatmap version helpers + the future-major warning; flag sync across features.json
  + DEFAULT_FEATURES + main.cpp + webapp KNOWN_FLAGS + server descriptions; plugin wiring
  (offsets from g_profile at hook sites, detection + loader present).
- Updated the tests that pinned the OLD invariants to the new ones: test_in_game_toggle
  (GOT/MOVE_DATA defines → g_profile fields; v0.8055→v0.8056; toast /6→/7; index 6/6→7/7;
  TOAST_VERSION), test_game_data (GAMEDATA path aliases + version + toast), test_pack_mode_pipeline
  (toast /7 + new flag in sum), test_release_workflow (expected DEFAULT_FEATURES set).
- Added `enable_game_profiles: true` to the repo features.json (the fresh-install set).
- Could NOT run here (unbuildable deps): test_webapp_js_syntax.py (quickjs — used node --check
  instead), test_song_previews.py (fsb5 — untouched by M17). Plugin .prx not compilable
  (no toolchain); new C++ syntax-checked in isolation (clang++ exit 0).



### Step 6 — version bumps + changelogs (done)
- `beat_saber_deluxe/src/main.cpp` PLUGIN_VERSION → **v0.8056**; CHANGELOG-PLUGIN.md `## [v0.8056] — 2026-12-09`.
- `beat_saber_deluxe/VERSION` → **0.5370**; CHANGELOG-PIPELINE.md `## v0.5370 (2026-12-09)`.
- `beat_saber_deluxe/webapp/VERSION` → **0.6.23**; CHANGELOG-WEBAPP.md `## 0.6.23 (2026-12-09)`.

### Step 7 — documentation sweep (done; CLAUDE.md §3.1 checklist)
- **Experiment log**: rotated — M15 block archived verbatim to
  `experiment_log_archive/experiment_log_m15-lower-difficulty-generation_exp285-295_2026-10-24_to_2026-11-07.md`;
  `experiment_log.md` rewritten with a fresh **M17** header + **Exp 296** entry (globally sequential).
- **`.agent/project_summary.md`**: Last Updated → 2026-12-09; Status → M17 framework shipped (code-complete,
  tests green, NOT yet hardware-verified for any new build); demoted M15 to "Prior"; added the Exp 296 row to the
  Recent Experiment Timeline.
- **`.agent/roadmap.md`**: appended `## M17 — Version-Agnostic Multi-Build Support` (request, scope, approach,
  what shipped, the onboarding process, remaining-when-a-build-is-available).
- **`.agent/context.yml`**: plugin_version 0.8056 / pipeline_version 0.5370 with M17 notes; added
  game_profiles_config / game_profiles_helper / derive_game_profile_script paths + deploy_path_game_profiles;
  `enable_game_profiles` in feature_flags (with the three-way-sync note); `--deploy-full` now implies
  `--deploy-game-profiles`.
- **`.agent/llm-wiki-knowledge-base/version-agnostic-game-profiles.md`** (created earlier) + index.md entry (present).
- **README.md (root)**: subtitle + version banner → v0.8056/0.5370/0.6.23 with the version-agnostic capability;
  new features-table row; softened the "patch 2.04" requirement row to point at the profile system.
- **`beat_saber_deluxe/README.md`**: title → plugin v0.8056 / pipeline v0.5370; new "v0.5370 Highlights" section;
  `--deploy-game-profiles` added to the commands table.
- **Decision — `.agent/current-feature-goals.md` left untouched**: it is a detailed goal doc for the older
  *metadata-display* feature, not a live per-milestone status file; a full M17 rewrite there would be risky churn
  with no clear owner. M17 goals live in roadmap.md (## M17) and project_summary.md instead.

### Step 8 — staging for review (next)
- `git add` (fine-grained, not -A) all M17 changes; present a suggested commit message. Do NOT commit/push
  (Danger-Mode guardrails + "do NOT commit without user approval").

### Environment note
- No PS4 attached this session and no PS4 toolchain → the `.prx` was not compiled and nothing was deployed.
  The framework is verified by the test suite + isolated C++ syntax check; the only hardware-proven profile is the
  unchanged CUSA12878@2.04 one. A real later-build profile must be derived + hardware-verified when a build is in hand.
