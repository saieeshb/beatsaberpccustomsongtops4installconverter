"""
Version-agnostic game profiles (M17, Exp 296).

A *game profile* pins one Beat Saber PS4 build (a title id + game version) to the
IL2CPP code offsets and struct offsets the Beat Saber Deluxe plugin needs. The
canonical table lives at ``beat_saber_deluxe/game_profiles.json`` and is deployed
to the AFR path so the plugin can pick the right offsets for whatever build is
running — instead of being hard-pinned to CUSA12878 v2.04.

This module is the Python counterpart to the plugin's loader (``load_game_profile``
in ``src/main.cpp``): same selection order (exact title+version → title only →
``default_profile``) and the same offset validation. It is pure/offline so the
pipeline, the derivation tool, and the tests can all share one implementation.
"""
from __future__ import annotations

import json
import os
from typing import Any

# The five IL2CPP RVAs the plugin MUST have to install its hooks, plus the two
# optional SceMoveData struct offsets (defaulted by the plugin when absent).
REQUIRED_IL2CPP_KEYS = (
    "tmp_set_text_rva",
    "tmp_settext_rva",
    "move_next_rva",
    "got_sce_move_read_recent_rva",
    "got_sce_pad_read_rva",
)
STRUCT_OFFSET_KEYS = ("move_data_button_off", "move_data_trigger_off")

# Mirror of the plugin's validation bound: an RVA must be non-zero and below this
# (128 MB — far beyond the eboot text span). Keeps a mistyped/zero offset from
# ever being applied.
MAX_RVA = 0x8000000

VALID_STATUSES = ("verified", "unverified", "template")

# The compiled-in default the plugin falls back to. Tests assert game_profiles.json
# agrees with main.cpp, so this is documentation of the invariant, not the source
# of truth (main.cpp + game_profiles.json are).
DEFAULT_PROFILE_KEY = "CUSA12878@2.04"


class GameProfileError(ValueError):
    """Raised for a malformed profiles table or an unusable selection."""


def default_profiles_path(project_root: str | None = None) -> str:
    """Path to the canonical game_profiles.json shipped in the repo."""
    if project_root is None:
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(project_root, "game_profiles.json")


def load_game_profiles(path: str) -> dict[str, Any]:
    """Load + shallow-validate a game_profiles.json file."""
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise GameProfileError("game_profiles.json top level must be an object")
    if not isinstance(data.get("profiles"), dict):
        raise GameProfileError("game_profiles.json must contain a 'profiles' object")
    return data


def parse_offset(value: Any) -> int:
    """Parse an offset value ('0x1D377C0', '0x18', 30700000, ...) to int."""
    if isinstance(value, bool):  # guard: bool is an int subclass
        raise GameProfileError(f"offset may not be a boolean: {value!r}")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        s = value.strip()
        if not s:
            raise GameProfileError("empty offset string")
        return int(s, 0)  # base-0 → 0x hex or decimal
    raise GameProfileError(f"unparseable offset: {value!r}")


def normalize_version(v: str) -> str:
    """'02.04' and '2.04' compare equal (strip leading zeros of the whole string)."""
    return (v or "").lstrip("0")


def version_matches(profile: dict[str, Any], version: str) -> bool:
    """True if `version` matches the profile's game_version or any alias."""
    if not version:
        return False
    want = normalize_version(version)
    if normalize_version(str(profile.get("game_version", ""))) == want:
        return True
    for alias in profile.get("aliases", []) or []:
        if normalize_version(str(alias)) == want:
            return True
    return False


def _selectable(key: str, profile: Any) -> bool:
    """Documentation keys ('_...') and non-objects are never selected."""
    return isinstance(key, str) and not key.startswith("_") and isinstance(profile, dict)


def select_profile(
    data: dict[str, Any],
    title_id: str,
    version: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """
    Pick the profile for a build. Order (highest first):
      2  exact title_id + matching version/alias
      1  title_id only
      0  default_profile (fallback)
    Raises GameProfileError if nothing — not even default_profile — resolves.
    """
    profiles = data.get("profiles", {})
    best_score = -1
    best_key: str | None = None
    for key, prof in profiles.items():
        if not _selectable(key, prof):
            continue
        if str(prof.get("title_id", "")) != title_id:
            continue
        score = 2 if (version and version_matches(prof, version)) else 1
        if score > best_score:
            best_score, best_key = score, key
    if best_key is not None:
        return best_key, profiles[best_key]

    # Fallback: the declared default profile.
    default_key = data.get("default_profile")
    if default_key and _selectable(default_key, profiles.get(default_key)):
        return default_key, profiles[default_key]

    raise GameProfileError(
        f"no game profile for title_id={title_id!r} version={version!r} "
        f"and no usable default_profile"
    )


def profile_offsets(profile: dict[str, Any]) -> dict[str, int]:
    """
    Return the parsed, validated offsets for a profile. Raises GameProfileError
    if a required IL2CPP RVA is missing, zero, or out of range (mirrors the
    plugin's validation — a profile that fails here would be rejected on-console).
    """
    il2cpp = profile.get("il2cpp", {})
    if not isinstance(il2cpp, dict):
        raise GameProfileError("profile 'il2cpp' must be an object")
    out: dict[str, int] = {}
    for k in REQUIRED_IL2CPP_KEYS:
        if k not in il2cpp:
            raise GameProfileError(f"missing required il2cpp offset: {k}")
        v = parse_offset(il2cpp[k])
        if v <= 0 or v >= MAX_RVA:
            raise GameProfileError(f"il2cpp offset {k}=0x{v:x} out of range (0, 0x{MAX_RVA:x})")
        out[k] = v
    struct = profile.get("struct_offsets", {}) or {}
    for k in STRUCT_OFFSET_KEYS:
        if k in struct:
            out[k] = parse_offset(struct[k])
    return out


def validate_profiles(data: dict[str, Any]) -> list[str]:
    """
    Return a list of human-readable problems with a profiles table. Empty list
    means valid. Template/documentation entries ('_...') are not checked for
    real offsets; selectable profiles must have a valid status and (unless marked
    'template') pass offset validation.
    """
    problems: list[str] = []
    if not isinstance(data.get("schema_version"), int):
        problems.append("schema_version must be an integer")
    profiles = data.get("profiles", {})
    if not profiles:
        problems.append("profiles object is empty")

    default_key = data.get("default_profile")
    if not default_key:
        problems.append("default_profile is not set")
    elif not _selectable(default_key, profiles.get(default_key)):
        problems.append(f"default_profile '{default_key}' is not a selectable profile")
    else:
        status = profiles[default_key].get("status")
        if status != "verified":
            problems.append(f"default_profile '{default_key}' should be 'verified' (is {status!r})")

    for key, prof in profiles.items():
        if not _selectable(key, prof):
            continue
        for req in ("title_id", "game_version"):
            if not prof.get(req):
                problems.append(f"profile '{key}' missing '{req}'")
        status = prof.get("status")
        if status not in VALID_STATUSES:
            problems.append(f"profile '{key}' has invalid status {status!r}")
        if status == "template":
            continue  # a template is not expected to carry real offsets
        try:
            profile_offsets(prof)
        except GameProfileError as exc:
            problems.append(f"profile '{key}': {exc}")
    return problems


def active_title_version(config: dict[str, Any]) -> tuple[str, str]:
    """Extract (title_id, version) from a pipeline config's `title` block."""
    title = config.get("title", {}) if isinstance(config, dict) else {}
    return str(title.get("id", "CUSA12878")), str(title.get("version", "2.04"))
