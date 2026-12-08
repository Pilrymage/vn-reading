#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Coverage probe, part 1: containers with a countable index.

Every handler returns (authority_label, authority_count, detail).  Failures are
reported as ("error", 0, str(exc)) so one broken format never kills the sweep.
"""
from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))

OUT = Path(__file__).resolve().parent / "raw_counts.json"
E = Path(r"F:\Galgame\_extract")


# ------------------------------------------------------------------ handlers
def h_npa(path: Path) -> tuple[str, int, str]:
    """N2System .npa: number of `.nss` script entries in the index."""
    import engine_npa as N

    raw, h, entries = N.open_npa(path)
    files = [e for e in entries if e.is_file]
    nss = [e for e in files if e.name.lower().endswith(".nss")]
    return "npa .nss 条目", len(nss), f"entries={len(entries)} files={len(files)} total={h.total} enc={h.encrypted} comp={h.compressed}"


def h_renpy_rpa(path: Path) -> tuple[str, int, str]:
    """Ren'Py .rpa: number of script files (.rpyc) in the archive index."""
    import engine_renpy as R

    raw = path.read_bytes()
    idx = R.read_index(raw)
    total = sum(len(v) for v in idx.values())
    rpy = [n for n in idx if n.lower().endswith((".rpyc", ".rpy"))]
    sample = sorted(rpy)[:3]
    return "rpa .rpyc 条目", len(rpy), f"files={total} script={len(rpy)} sample={sample}"


def h_xfl(path: Path) -> tuple[str, int, str]:
    """Liar-soft .xfl: number of `.gsc` script members."""
    import engine_liarsoft as L

    mem = L.read_xfl(path)
    gsc = [k for k in mem if k.lower().endswith(".gsc")]
    return "xfl .gsc 成员", len(gsc), f"members={len(mem)} gsc={len(gsc)}"


def h_wsc(path: Path) -> tuple[str, int, str]:
    """AdvHD/WillPlus .arc with a WSC index: number of script entries."""
    import struct

    raw = path.read_bytes()
    if raw[4:8] != b"WSC\x00":
        return "wsc 条目", 0, f"not WSC: {raw[:8]!r}"
    count = struct.unpack_from("<I", raw, 8)[0]
    return "wsc 条目", count, f"ver={struct.unpack_from('<I', raw, 0)[0]} count={count}"


def h_siglus_scene(path: Path) -> tuple[str, int, str]:
    """Siglus Scene.pck: number of scenes in the pack index."""
    import engine_siglus as S

    pk = S.open_pack(path)
    idx = pk._index()
    return "Scene.pck 场景", len(idx), f"header={pk.header!r:.120}"


def h_xp3(path: Path) -> tuple[str, int, str]:
    """KiriKiri .xp3: number of scenario-ish entries in the index."""
    import engine_kirikiri_xp3z as X

    ents = X.read_index(path)
    scen = [e for e in ents if e["name"].lower().endswith((".ks", ".scn", ".txt", ".tjs"))]
    return "xp3 脚本条目", len(scen), f"entries={len(ents)} scen={len(scen)}"


def h_loose(pattern: str, base: Path, label: str) -> tuple[str, int, str]:
    """Loose script files on disk: the index *is* the directory listing."""
    files = sorted(base.rglob(pattern)) if base.is_dir() else []
    return label, len(files), f"first={[f.name for f in files[:3]]} bytes={sum(f.stat().st_size for f in files)}"


JOBS = [
    ("029-Totono", h_npa, E / "029-Totono" / "nss.npa"),
    ("058-Demonbane", h_npa, E / "058-Demonbane" / "nss.npa"),
    ("021-Chaos;Head", lambda p: h_loose("sce_*.rpyc", p, "散装 .rpyc 场景"),
     E / "021-Chaos;Head" / "game" / "script"),
    ("048-Myth", h_renpy_rpa, E / "048-Myth" / "MYTH" / "game" / "scenario.rpa"),
    ("075-Fatal Twelve", h_renpy_rpa, E / "075-Fatal Twelve" / "Fatal Twelve" / "game" / "scenario.rpa"),
    ("039-Sekien no Inganock", h_xfl, E / "039-Sekien no Inganock" / "scr.xfl"),
    ("040-Ourai no Gahkthun", h_xfl, E / "040-Ourai no Gahkthun" / "黄雷的伽克苏恩" / "scr.xfl"),
    ("043-Forest", h_xfl, E / "043-Forest" / "scr.xfl"),
    ("042-Cannonball", lambda p: h_loose("*.gsc", p, "散装 .gsc 脚本"),
     E / "042-Cannonball" / "scr"),
    ("044-IO", h_wsc, E / "044-IO" / "Ｉ／Ｏ‐revisionⅡ" / "Rio.arc"),
    ("106-Yume Miru Kusuri", h_wsc, E / "106-Yume Miru Kusuri" / "梦见之药" / "rio.arc"),
    ("087-Angel Beats! First Beat", h_siglus_scene,
     E / "087-Angel Beats! First Beat" / "Angel Beats! -1st beat- v1.03" / "Scene.chs"),
]

if __name__ == "__main__":
    rows = []
    for book, fn, path in JOBS:
        print(f"#### {book} <- {path}")
        if not path.exists():
            print("   MISSING")
            continue
        try:
            label, n, detail = fn(path)
            print(f"   {label} = {n}   [{detail}]")
            rows.append({"book": book, "file": str(path), "label": label, "count": n, "detail": detail})
        except Exception as exc:  # noqa: BLE001
            print("   ERROR", exc)
            traceback.print_exc(limit=2)
            rows.append({"book": book, "file": str(path), "label": "error", "count": 0, "detail": str(exc)})
    OUT.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("->", OUT)
