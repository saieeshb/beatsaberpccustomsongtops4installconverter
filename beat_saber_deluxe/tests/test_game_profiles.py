"""
Tests for M17 — version-agnostic game profiles.

Covers:
  * the shipped game_profiles.json parses + validates
  * the default profile's offsets equal the plugin's COMPILED-IN defaults
    (parsed out of src/main.cpp — guards the zero-regression invariant)
  * selection order: exact title+version → title-only → default_profile
  * offset parsing + validation (zero / out-of-range rejected)
  * forward-tolerant beatmap version helpers
  * flag sync: enable_game_profiles present in features.json, DEFAULT_FEATURES,
    the plugin, and the webapp KNOWN_FLAGS
"""
import json
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(HERE)
TOOLS_DIR = os.path.join(PROJECT_ROOT, "tools")
sys.path.insert(0, TOOLS_DIR)

import game_profiles as gp  # noqa: E402

MAIN_CPP = os.path.join(PROJECT_ROOT, "src", "main.cpp")
PROFILES_JSON = os.path.join(PROJECT_ROOT, "game_profiles.json")


@pytest.fixture(scope="module")
def data():
    return gp.load_game_profiles(PROFILES_JSON)


@pytest.fixture(scope="module")
def main_cpp():
    with open(MAIN_CPP, encoding="utf-8") as f:
        return f.read()


# ── the shipped table ───────────────────────────────────────────────────────
def test_profiles_json_parses_and_validates(data):
    assert gp.validate_profiles(data) == []


def test_default_profile_present_and_verified(data):
    key = data["default_profile"]
    assert key in data["profiles"]
    assert data["profiles"][key]["status"] == "verified"


def test_default_profile_is_cusa12878_v204(data):
    assert data["default_profile"] == "CUSA12878@2.04"
    prof = data["profiles"]["CUSA12878@2.04"]
    assert prof["title_id"] == "CUSA12878"
    assert prof["game_version"] == "2.04"


def test_template_is_not_selectable(data):
    # _example_template lives OUTSIDE 'profiles' and must never be chosen.
    assert "_example_template" not in data["profiles"]
    # even a would-be CUSAxxxxx build cannot resolve to a template.
    with pytest.raises(gp.GameProfileError):
        gp.select_profile({"profiles": {}, "default_profile": None}, "CUSAxxxxx", "1.0")


# ── the zero-regression invariant: JSON defaults == compiled defaults ────────
def _compiled_defaults(main_cpp_text):
    """Parse the g_profile initializer in main.cpp into a dict of ints."""
    m = re.search(r"static GameProfile g_profile = \{(.*?)\};", main_cpp_text, re.S)
    assert m, "g_profile initializer not found in main.cpp"
    nums = re.findall(r"0x[0-9A-Fa-f]+", m.group(1))
    # Order mirrors the struct: set_text, settext, move_next, got_move, got_pad,
    # button_off, trigger_off.
    assert len(nums) >= 7, nums
    keys = ["tmp_set_text_rva", "tmp_settext_rva", "move_next_rva",
            "got_sce_move_read_recent_rva", "got_sce_pad_read_rva",
            "move_data_button_off", "move_data_trigger_off"]
    return {k: int(v, 16) for k, v in zip(keys, nums[:7])}


def test_json_default_offsets_match_compiled_plugin_defaults(data, main_cpp):
    """The shipped CUSA12878@2.04 profile must equal main.cpp's g_profile init —
    otherwise deploying game_profiles.json on the known-good target would change
    behavior (the whole point is that it's a no-op there)."""
    compiled = _compiled_defaults(main_cpp)
    prof = data["profiles"]["CUSA12878@2.04"]
    parsed = gp.profile_offsets(prof)
    for key, val in compiled.items():
        assert parsed[key] == val, f"{key}: json 0x{parsed[key]:x} != compiled 0x{val:x}"


def test_compiled_defaults_are_the_known_v204_values(main_cpp):
    compiled = _compiled_defaults(main_cpp)
    assert compiled["tmp_set_text_rva"] == 0x2D35BE0
    assert compiled["tmp_settext_rva"] == 0x2D3E1D0
    assert compiled["move_next_rva"] == 0x1D377C0
    assert compiled["got_sce_move_read_recent_rva"] == 0x1C634E8
    assert compiled["got_sce_pad_read_rva"] == 0x1C63500
    assert compiled["move_data_button_off"] == 0x18
    assert compiled["move_data_trigger_off"] == 0x1A


# ── selection order ──────────────────────────────────────────────────────────
def test_select_exact_title_and_version(data):
    key, _ = gp.select_profile(data, "CUSA12878", "2.04")
    assert key == "CUSA12878@2.04"


def test_select_normalizes_leading_zero_version(data):
    # param.sfo APP_VER is "02.04"; must match the profile's "2.04".
    key, _ = gp.select_profile(data, "CUSA12878", "02.04")
    assert key == "CUSA12878@2.04"


def test_select_title_only_fallback(data):
    key, _ = gp.select_profile(data, "CUSA12878", "9.99")
    assert key == "CUSA12878@2.04"


def test_select_default_fallback_for_unknown_title(data):
    key, _ = gp.select_profile(data, "CUSA99999", "1.00")
    assert key == data["default_profile"]


def test_select_prefers_version_match_over_title_only():
    d = {
        "default_profile": "T@1.0",
        "profiles": {
            "T@1.0": {"title_id": "CUSA00001", "game_version": "1.0",
                      "status": "verified",
                      "il2cpp": {k: "0x1000" for k in gp.REQUIRED_IL2CPP_KEYS}},
            "T@2.0": {"title_id": "CUSA00001", "game_version": "2.0",
                      "status": "verified",
                      "il2cpp": {k: "0x2000" for k in gp.REQUIRED_IL2CPP_KEYS}},
        },
    }
    assert gp.select_profile(d, "CUSA00001", "2.0")[0] == "T@2.0"
    assert gp.select_profile(d, "CUSA00001", "1.0")[0] == "T@1.0"


def test_alias_matching():
    d = {
        "default_profile": "T@2.04",
        "profiles": {
            "T@2.04": {"title_id": "CUSA1", "game_version": "2.04",
                       "aliases": ["2.4"], "status": "verified",
                       "il2cpp": {k: "0x1000" for k in gp.REQUIRED_IL2CPP_KEYS}},
        },
    }
    key, prof = gp.select_profile(d, "CUSA1", "2.4")
    assert key == "T@2.04"
    assert gp.version_matches(prof, "2.4")


# ── offset parsing / validation ──────────────────────────────────────────────
def test_parse_offset_forms():
    assert gp.parse_offset("0x1D377C0") == 0x1D377C0
    assert gp.parse_offset("0x18") == 0x18
    assert gp.parse_offset(24) == 24
    with pytest.raises(gp.GameProfileError):
        gp.parse_offset(True)
    with pytest.raises(gp.GameProfileError):
        gp.parse_offset("")


def test_profile_offsets_rejects_zero_and_out_of_range():
    base = {k: "0x1000" for k in gp.REQUIRED_IL2CPP_KEYS}
    bad_zero = {"il2cpp": {**base, "move_next_rva": "0x0"}}
    with pytest.raises(gp.GameProfileError):
        gp.profile_offsets(bad_zero)
    bad_big = {"il2cpp": {**base, "move_next_rva": hex(gp.MAX_RVA + 1)}}
    with pytest.raises(gp.GameProfileError):
        gp.profile_offsets(bad_big)


def test_profile_offsets_missing_key():
    partial = {"il2cpp": {"move_next_rva": "0x1000"}}
    with pytest.raises(gp.GameProfileError):
        gp.profile_offsets(partial)


def test_validate_flags_unverified_with_bad_offsets():
    d = {
        "schema_version": 1,
        "default_profile": "ok",
        "profiles": {
            "ok": {"title_id": "CUSA1", "game_version": "1", "status": "verified",
                   "il2cpp": {k: "0x1000" for k in gp.REQUIRED_IL2CPP_KEYS}},
            "bad": {"title_id": "CUSA2", "game_version": "1", "status": "unverified",
                    "il2cpp": {k: "0x0" for k in gp.REQUIRED_IL2CPP_KEYS}},
        },
    }
    problems = gp.validate_profiles(d)
    assert any("bad" in p for p in problems)


def test_validate_allows_template_without_real_offsets():
    d = {
        "schema_version": 1,
        "default_profile": "ok",
        "profiles": {
            "ok": {"title_id": "CUSA1", "game_version": "1", "status": "verified",
                   "il2cpp": {k: "0x1000" for k in gp.REQUIRED_IL2CPP_KEYS}},
            "tmpl": {"title_id": "CUSAx", "game_version": "x", "status": "template",
                     "il2cpp": {k: "0x0" for k in gp.REQUIRED_IL2CPP_KEYS}},
        },
    }
    assert gp.validate_profiles(d) == []


# ── forward-tolerant beatmap versions ────────────────────────────────────────
def test_beatmap_version_helpers():
    import full_custom_song_pipeline as fp
    assert fp.beatmap_major_version({"version": "3.2.0"}) == 3
    assert fp.beatmap_major_version({"_version": "2.6.0"}) == 2
    assert fp.beatmap_major_version({"version": "4.1.0"}) == 4
    assert fp.beatmap_major_version({}) is None
    assert fp.is_known_beatmap_version({"version": "3.2.0"})
    assert fp.is_known_beatmap_version({"version": "4.0.0"})
    assert not fp.is_known_beatmap_version({"version": "5.0.0"})


def test_warn_on_future_beatmap_major(caplog):
    import logging

    import full_custom_song_pipeline as fp
    with caplog.at_level(logging.WARNING):
        warned = fp.warn_if_unknown_beatmap_version({"version": "5.0.0"}, context="x.dat")
    assert warned is True
    # a known version does not warn
    assert fp.warn_if_unknown_beatmap_version({"version": "3.2.0"}) is False
    assert fp.warn_if_unknown_beatmap_version({"version": "4.0.0"}) is False


# ── flag sync: the four places the rule says must agree ──────────────────────
def test_flag_in_features_json():
    with open(os.path.join(PROJECT_ROOT, "features.json"), encoding="utf-8") as f:
        feats = json.load(f)
    assert feats.get("enable_game_profiles") is True


def test_flag_in_default_features():
    import full_custom_song_pipeline as fp
    assert fp.DEFAULT_FEATURES.get("enable_game_profiles") is True


def test_flag_in_plugin(main_cpp):
    assert "g_feature_game_profiles" in main_cpp
    assert 'strcmp(key, "enable_game_profiles")' in main_cpp


def test_flag_in_webapp_known_flags():
    with open(os.path.join(PROJECT_ROOT, "webapp", "adapters", "ps4.py"), encoding="utf-8") as f:
        code = f.read()
    assert '"enable_game_profiles"' in code


def test_flag_has_webapp_description():
    with open(os.path.join(PROJECT_ROOT, "webapp", "server.py"), encoding="utf-8") as f:
        code = f.read()
    assert '"enable_game_profiles"' in code


# ── plugin wiring: offsets come from g_profile, detection exists ─────────────
def test_plugin_uses_profile_fields_at_hook_sites(main_cpp):
    assert "il2cpp_base + g_profile.tmp_set_text_rva" in main_cpp
    assert "il2cpp_base + g_profile.move_next_rva" in main_cpp
    assert "g_profile.got_sce_move_read_recent_rva" in main_cpp
    assert "g_profile.got_sce_pad_read_rva" in main_cpp


def test_plugin_has_detection_and_loader(main_cpp):
    assert "detect_game_build" in main_cpp
    assert "load_game_profile" in main_cpp
    assert "/app0/sce_sys/param.sfo" in main_cpp
    # falls back safely: compiled defaults when the flag is off
    assert "enable_game_profiles=0" in main_cpp


def test_active_title_version_from_config():
    assert gp.active_title_version({"title": {"id": "CUSA1", "version": "3.0"}}) == ("CUSA1", "3.0")
    assert gp.active_title_version({}) == ("CUSA12878", "2.04")
