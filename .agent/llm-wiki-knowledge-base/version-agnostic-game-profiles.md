---
name: version-agnostic-game-profiles
description: "M17: how BSD supports Beat Saber PS4 builds other than CUSA12878 v2.04 — game_profiles.json pins each build's IL2CPP offsets, the plugin detects the running build and loads them, with the compiled-in v2.04 values as the always-safe fallback."
metadata:
  type: architecture
---

# Version-Agnostic Game Profiles (M17)

## The problem

Before M17 the plugin was hard-pinned to **CUSA12878 v2.04** in two ways:

1. **Title id** — `#define TITLE_ID "CUSA12878"` was concatenated at compile time
   into every AFR path (log, redirects.json, features.json, song_metadata.json,
   game_data_*). A different title id (region/edition) had nowhere to read/write.
2. **IL2CPP offsets** — five absolute RVAs derived from the v2.04 eboot were used
   as `il2cpp_base + <literal>`:
   - `0x2D35BE0` TMP_Text `set_text` (virtual slot) — see [[textmeshpro-ui-hooking]]
   - `0x2D3E1D0` TMP_Text `SetText` (non-virtual)
   - `0x1D377C0` `<SetDataFromLevelAsync>…MoveNext` — the song name/artist hook
   - GOT slot `0x1c634e8` `sceMoveReadStateRecent`, `0x1c63500` `scePadRead`
     (see [[ps4-controller-input-from-plugin]] and [[in-game-plugin-toggle]])
   plus SceMoveData field offsets `0x18`/`0x1A`.

Any later Beat Saber build (a patched CUSA12878, or another title id) has a
different binary layout, so those RVAs point at the wrong code — the metadata
swaps and the Move hotkey would hook garbage (a CE-34878-0 risk). Note that
`find_il2cpp_module_base()` was already version-agnostic (it matches the module
named "Il2Cpp", not an address), so **only the title id and the offsets** needed
to become data.

## The solution: game profiles

A **game profile** pins one build (a `title_id` + `game_version`) to its offsets.
The canonical table is `beat_saber_deluxe/game_profiles.json`:

```json
{
  "schema_version": 1,
  "default_profile": "CUSA12878@2.04",
  "profiles": {
    "CUSA12878@2.04": {
      "title_id": "CUSA12878",
      "game_version": "2.04",
      "aliases": ["02.04", "2.4"],
      "status": "verified",
      "il2cpp": {
        "tmp_set_text_rva": "0x2D35BE0",
        "tmp_settext_rva": "0x2D3E1D0",
        "move_next_rva": "0x1D377C0",
        "got_sce_move_read_recent_rva": "0x1c634e8",
        "got_sce_pad_read_rva": "0x1c63500"
      },
      "struct_offsets": { "move_data_button_off": "0x18", "move_data_trigger_off": "0x1A" }
    }
  },
  "_example_template": { "...": "ignored — keys starting with '_' are never selected" }
}
```

- Offsets are strings parsed as base-0 ints (`0x…`). RVAs are relative to the
  IL2CPP module base; GOT RVAs to the eboot module base.
- `status`: `verified` (hardware-proven), `unverified` (offsets filled but not yet
  tested on console), `template` (placeholders). The `default_profile` must be
  `verified`.

## How the plugin uses it (`src/main.cpp`)

At `module_start`, **before anything logs**:

1. `detect_game_build()` reads `/app0/sce_sys/param.sfo` (a bounds-checked SFO
   parser) for `TITLE_ID` and `APP_VER`. The title id is validated as
   `[A-Z]{4}[0-9]{5}`; anything else → keep the compiled `DEFAULT_TITLE_ID`.
   `/app0` is readable in-process (same mounts the [[game-data-extractor]] uses).
2. `resolve_paths()` rebuilds every AFR path from the detected title id. On
   CUSA12878 the strings are byte-identical to the old compile-time macros (which
   now survive only as aliases onto the runtime globals).
3. `load_game_profile()` reads `<afr>/game_profiles.json` and overrides the
   offsets in `GameProfile g_profile` (whose defaults are the v2.04 values).
   Selection order: **exact title+version → title-only → `default_profile`**.
   Every required RVA is **validated** (non-zero, `< 0x8000000`); if the file is
   missing, the `enable_game_profiles` flag is off, no profile matches, or any
   RVA is out of range, the compiled v2.04 defaults stand.

The hook-install, GOT-hijack, and SceMoveData sites all read `g_profile.*`.

### Zero-regression invariant

On CUSA12878 v2.04: the resolved paths equal the old ones, and the shipped
profile's offsets equal the compiled `g_profile` initializer — so deploying
`game_profiles.json` there is a **verifiable no-op**. A unit test
(`tests/test_game_profiles.py`) parses the `g_profile` initializer out of
`main.cpp` and asserts it equals the JSON default profile, guarding this forever.
`enable_game_profiles = false` forces pure compiled behavior.

## The pipeline side

- `tools/game_profiles.py` mirrors the plugin's load/validate/select/offset logic
  in Python (one implementation, shared by the pipeline, the tool, and tests).
- Config gains `title.version` (default `"2.04"`); the active profile is selected
  from `title.id` + `title.version`.
- `--deploy-game-profiles` uploads `game_profiles.json` to the AFR path;
  `--deploy-full` and `--deploy-features` ship it too. `_preflight_game_profiles`
  validates and warns when the configured build only resolves to a title-only or
  default fallback.
- `enable_game_profiles` is in `DEFAULT_FEATURES` and the webapp `KNOWN_FLAGS`
  (see [[feature-flags]] — the three-way sync rule).

## Adding support for a NEW build

The five IL2CPP RVAs **cannot be auto-derived** — they must be found in the new
build's own `eboot.bin` / `global-metadata.dat` with Il2CppDumper-class analysis
(the same symbols listed above; see [[ps4-il2cpp-metadata-loading]] and
`development/scripts/ps4_elf_imports.py` for the GOT-slot decoding approach).

Workflow:
1. Dump the build; run `development/scripts/derive_game_profile.py --dump <dir>` to
   read its title id + version and scaffold a `<TITLE_ID>@<version>` profile.
2. Fill the five RVAs (and the struct offsets if they differ); set `status`
   `unverified`; `--merge` it into `game_profiles.json` (the tool validates).
3. Set the config `title.version` to that build and `--deploy-game-profiles`.
4. **Hardware-test** (boot log prints the detected `title@version` and the applied
   offsets; verify the metadata swaps + Move hotkey work). Only then mark the
   profile `verified`.

Until verified, a half-filled or wrong profile is safe: the plugin validates each
RVA and falls back to the compiled v2.04 offsets, so the worst case on a mismatched
build is "no metadata swaps / no hotkey", never a hook at a bad address from a
zero/garbage offset.

## Forward-tolerant PC map formats

Separately, the conversion pipeline tolerates later BeatSaver/PC beatmap schemas:
`KNOWN_BEATMAP_MAJORS = {2,3,4}` with `warn_if_unknown_beatmap_version` logging a
clear warning (rather than silently mishandling) when a map declares a future
major like v5 — handled as best-effort V3. See [[beatmap-conversion-pipeline]].
