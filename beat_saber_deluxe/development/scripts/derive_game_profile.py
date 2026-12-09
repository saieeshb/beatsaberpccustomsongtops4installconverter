#!/usr/bin/env python3
"""
derive_game_profile.py — scaffold / merge a game_profiles.json entry for a NEW
Beat Saber PS4 build (M17, Exp 296).

The Beat Saber Deluxe plugin is version-agnostic: it reads game_profiles.json for
the IL2CPP code offsets of whatever build is running (see
beat_saber_deluxe/game_profiles.json and
.agent/llm-wiki-knowledge-base/version-agnostic-game-profiles.md). This tool helps
you add a profile for a build other than CUSA12878 v2.04.

What it CAN do automatically:
  • read a build's title id + version from its param.sfo (a dump, or /app0 copy)
  • print a ready-to-fill profile block keyed "<TITLE_ID>@<version>"
  • merge a completed profile into game_profiles.json, validating it first

What it CANNOT do automatically:
  • compute the five IL2CPP RVAs. Those must be found in the build's own binary
    (eboot.bin / global-metadata.dat) with Il2CppDumper-class analysis — the same
    symbols the v2.04 profile pins:
      tmp_set_text_rva   TMPro.TMP_Text::set_text(string)          (virtual slot)
      tmp_settext_rva    TMPro.TMP_Text::SetText(string)           (non-virtual)
      move_next_rva      <SetDataFromLevelAsync>d__NN::MoveNext()  (song metadata)
      got_sce_move_read_recent_rva   eboot GOT slot: sceMoveReadStateRecent
      got_sce_pad_read_rva           eboot GOT slot: scePadRead
    See development/scripts/ps4_elf_imports.py for the GOT-slot decoding approach.

Until a profile is hardware-proven, keep its status "unverified". The plugin
validates every RVA on-console (non-zero, < 0x8000000) and falls back to its
compiled-in v2.04 offsets if a profile is missing or invalid, so a half-filled
profile is safe to ship — it simply won't take effect.

USAGE
  # detect title+version from a dump and print a scaffold profile:
  python3 derive_game_profile.py --dump /path/to/ps4_dump/CUSAxxxxx-patch
  python3 derive_game_profile.py --param-sfo /path/to/param.sfo

  # fill offsets and merge into game_profiles.json:
  python3 derive_game_profile.py --param-sfo param.sfo \
      --set move_next_rva=0x1D40000 --set tmp_set_text_rva=0x2D40000 ... \
      --merge --status unverified

  # validate the whole table:
  python3 derive_game_profile.py --validate
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
TOOLS_DIR = os.path.join(PROJECT_ROOT, "tools")
sys.path.insert(0, TOOLS_DIR)

import game_profiles as gp  # noqa: E402

PLACEHOLDER = "0x0"


def parse_param_sfo(path: str) -> dict:
    """Minimal param.sfo reader → {KEY: value}. Mirrors the plugin's parser."""
    with open(path, "rb") as fh:
        buf = fh.read()
    if buf[:4] != b"\x00PSF":
        raise ValueError(f"{path}: not a param.sfo (bad magic)")
    key_table, data_table, entries = struct.unpack_from("<III", buf, 0x08)
    out: dict = {}
    for i in range(entries):
        e = 0x14 + i * 16
        key_off, fmt, data_len, _max, data_off = struct.unpack_from("<HHIII", buf, e)
        kstart = key_table + key_off
        kend = buf.index(b"\x00", kstart)
        key = buf[kstart:kend].decode("utf-8", "replace")
        dstart = data_table + data_off
        raw = buf[dstart:dstart + data_len]
        if fmt in (0x0004, 0x0204):          # utf8-special / utf8
            out[key] = raw.split(b"\x00", 1)[0].decode("utf-8", "replace")
        elif fmt == 0x0404:                  # int32
            out[key] = struct.unpack_from("<I", raw, 0)[0]
        else:
            out[key] = raw
    return out


def find_param_sfo(dump_dir: str) -> str:
    for cand in (
        os.path.join(dump_dir, "sce_sys", "param.sfo"),
        os.path.join(dump_dir, "param.sfo"),
    ):
        if os.path.exists(cand):
            return cand
    for root, _dirs, files in os.walk(dump_dir):
        if "param.sfo" in files:
            return os.path.join(root, "param.sfo")
    raise FileNotFoundError(f"no param.sfo under {dump_dir}")


def detect_build(args) -> tuple[str, str]:
    sfo_path = args.param_sfo or (find_param_sfo(args.dump) if args.dump else None)
    if not sfo_path:
        raise SystemExit("provide --dump DIR or --param-sfo FILE to detect the build")
    sfo = parse_param_sfo(sfo_path)
    title = str(sfo.get("TITLE_ID", "")).strip()
    version = str(sfo.get("APP_VER", "")).strip()
    if not title:
        raise SystemExit(f"{sfo_path}: no TITLE_ID")
    print(f"# detected from {sfo_path}:")
    print(f"#   TITLE_ID = {title}")
    print(f"#   APP_VER  = {version or '(absent)'}")
    print(f"#   TITLE    = {sfo.get('TITLE', '(absent)')}")
    return title, version or "0.00"


def scaffold_profile(title: str, version: str, status: str, overrides: dict) -> dict:
    il2cpp = {k: overrides.get(k, PLACEHOLDER) for k in gp.REQUIRED_IL2CPP_KEYS}
    struct_off = {
        "move_data_button_off": overrides.get("move_data_button_off", "0x18"),
        "move_data_trigger_off": overrides.get("move_data_trigger_off", "0x1A"),
    }
    return {
        "title_id": title,
        "game_version": version,
        "aliases": [],
        "status": status,
        "description": f"Beat Saber PS4 {title} v{version} — derived {status}.",
        "il2cpp": il2cpp,
        "struct_offsets": struct_off,
    }


def parse_set(pairs: list[str]) -> dict:
    out = {}
    for p in pairs or []:
        if "=" not in p:
            raise SystemExit(f"--set expects key=value, got {p!r}")
        k, v = p.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Scaffold/merge a game_profiles.json entry for a new build.")
    ap.add_argument("--dump", help="path to a decrypted game dump (reads sce_sys/param.sfo)")
    ap.add_argument("--param-sfo", help="path to a param.sfo directly")
    ap.add_argument("--set", action="append", default=[], metavar="key=0x...",
                    help="offset override (repeatable), e.g. --set move_next_rva=0x1D40000")
    ap.add_argument("--status", default="unverified", choices=gp.VALID_STATUSES,
                    help="status for the scaffolded profile (default: unverified)")
    ap.add_argument("--profiles", default=gp.default_profiles_path(PROJECT_ROOT),
                    help="game_profiles.json path (default: the repo's)")
    ap.add_argument("--merge", action="store_true",
                    help="merge the scaffolded profile into game_profiles.json")
    ap.add_argument("--set-default", action="store_true",
                    help="with --merge, also point default_profile at the new key")
    ap.add_argument("--dry-run", action="store_true", help="print, don't write")
    ap.add_argument("--validate", action="store_true", help="validate game_profiles.json and exit")
    args = ap.parse_args(argv)

    if args.validate:
        data = gp.load_game_profiles(args.profiles)
        problems = gp.validate_profiles(data)
        if problems:
            print("INVALID game_profiles.json:")
            for p in problems:
                print(f"  - {p}")
            return 1
        print(f"game_profiles.json is valid ({len(data.get('profiles', {}))} profiles).")
        return 0

    title, version = detect_build(args)
    key = f"{title}@{version}"
    overrides = parse_set(args.set)
    profile = scaffold_profile(title, version, args.status, overrides)

    print(f"\n# profile key: {key}")
    print(json.dumps({key: profile}, indent=2))

    missing = [k for k in gp.REQUIRED_IL2CPP_KEYS if profile["il2cpp"][k] == PLACEHOLDER]
    if missing:
        print(f"\n# NOTE: fill these offsets before this profile does anything: {', '.join(missing)}")

    if not args.merge:
        print("\n# (re-run with --merge to add it to game_profiles.json)")
        return 0

    data = gp.load_game_profiles(args.profiles)
    data.setdefault("profiles", {})[key] = profile
    if args.set_default:
        data["default_profile"] = key

    # Validate the merged result (templates/unverified are allowed; invalid
    # offsets on a non-template entry are reported).
    problems = gp.validate_profiles(data)
    if problems and args.status != "template":
        print("\n# merge would produce problems:")
        for p in problems:
            print(f"#   - {p}")

    if args.dry_run:
        print("\n# --dry-run: not written. Resulting file would be:")
        print(json.dumps(data, indent=2))
        return 0

    with open(args.profiles, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
        fh.write("\n")
    print(f"\n# merged '{key}' into {args.profiles}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
