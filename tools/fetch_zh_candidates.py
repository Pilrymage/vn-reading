#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Download, extract, and verify shinnku Chinese (熟肉) VN candidates.

Reads `data/shinnku_zh_candidates.json`, downloads selected rows to
`F:\\Galgame\\_zh_candidates\\{row:03d}-{slug}\\{filename}` (never touching
existing `F:\\Galgame\\{row:03d}-...` archives), extracts with `7z` to
`F:\\Galgame\\_extract_zh\\{row:03d}-{slug}\\`, inspects engine type,
localization artifacts, container/script text encoding, and persists
verification results to `data/shinnku_zh_verify.json`.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
DATA_DIR = TOOLS_DIR.parent / "data"
CANDIDATES_JSON = DATA_DIR / "shinnku_zh_candidates.json"
VERIFY_JSON = DATA_DIR / "shinnku_zh_verify.json"

DL_ROOT = Path(r"F:\Galgame\_zh_candidates")
EXTRACT_ROOT = Path(r"F:\Galgame\_extract_zh")

sys.path.insert(0, str(TOOLS_DIR))

# High-frequency Chinese function/common chars that separate real Chinese prose
# from Shift-JIS bytes misdecoded as GBK.
COMMON_SIMP = set("的一是在不了有和人这中大为上个国我以要他时来用们生到作地于出就分对成会可主发年动同工也能下过子说产种面而方后多定行学法所民得经还进着等部家电力里如水化高自二理起小物现实加两体制机当使点从业本去把性好应开它合还因由其些然前外天政四日那社义事平形相全表间样与关各重新线内数正心反你明看原又么利比或但质气第向道命此变条只没结解问意建月公无系军很情者最立代想已通并提直题党程展五果料象员革位入常文总次品式活设及管特件长求老头基资边流路级少图山统接知较将组见计别她手角期根论运农指几九区强放决西被干做必战先回则任取据处队南给色光门即保治北造百规热领七海口东导器压志世金增争济阶油思术极交受联什认六共权收证改清己美再采转更单风切打白教速花带安场身车例真务具万每目至达走积示议声报斗完类八离华名确才科张信马节话米整空元况今集温传土许步群广石记需段研界拉林律叫且究观越织装影算低持音众书布复容儿须际商非验连断深难近矿千周委素技备半办青省列习响约支般史感劳便团往酸历市克何除消构府称太准精值号率族维划选标写存候毛亲快效斯院查江型眼王按格养易置派层片始却专状育厂京识适属圆包火住调满县局照参红细引听该铁价严")
COMMON_TRAD = set("的一是在不了有和人這中大為上個國我以要他時來用們生到作地於出就分對成會可主發年動同工也能下過子說產種面而方後多定行學法所民得經還進著等部家電力裡如水化高自二理起小物現實加兩體制機當使點從業本去把性好應開它合還因由其些然前外天政四日那社義事平形相全表間樣與關各重新線內數正心反你明看原又麼利比或但質氣第向道命此變條只沒結解問意建月公無系軍很情者最立代想已通並提直題黨程展五果料象員革位入常文總次品式活設及管特件長求老頭基資邊流路級少圖山統接知較將組見計別她手角期根論運農指幾九區強放決西被幹做必戰先回則任取據處隊南給色光門即保治北造百規熱領七海口東導器壓志世金增爭濟階油思術極交受聯什認六共權收證改清己美再採轉更單風切打白教速花帶安場身車例真務具萬每目至達走積示議聲報斗完類八離華名確才科張信馬節話米整空元況今集溫傳土許步群廣石記需段研界拉林律叫且究觀越織裝影算低持音眾書布復容兒須際商非驗連斷深難近礦千周委素技備半辦青省列習響約支般史感勞便團往酸歷市克何除消構府稱太準精值號率族維劃選標寫存候毛親快效斯院查江型眼王按格養易置派層片始卻專狀育廠京識適屬圓包火住調滿縣局照參紅細引聽該鐵價嚴")
SIMPLIFIED_ONLY = set("这个们说时会为后发学实国对开关门问题点长东车马鸟风飞书画听写买卖读语汉难样么几从众仅价优")
TRADITIONAL_ONLY = set("這個們說時會為後發學實國對開關門問題點長東車馬鳥風飛書畫聽寫買賣讀語漢難樣麼幾從眾僅價優")

PATCH_HINT_RE = re.compile(
    r"(_chs|_cn|^cn[_\-.]|^chs[_\-.]|patch|汉化|中文|简体|繁体|gbk|utf8|_sc|_tc|reallive_cn|r11_chs|cn\.exe|chs\.exe)",
    re.I,
)
CJK_RE = re.compile(r"[\u4e00-\u9fff]")

TEXT_EXTS = {
    ".txt", ".ks", ".nps", ".ini", ".cfg", ".htm", ".html", ".xml", ".json",
    ".csv", ".scn", ".ast", ".rpy", ".tjs", ".asd", ".lst", ".md", ".nfo",
}
SCRIPT_ARCHIVE_EXTS = {
    ".xp3", ".pak", ".pk2", ".chs", ".npa", ".nps", ".scn", ".dat", ".bin",
    ".afs", ".arc", ".mes", ".gsc", ".lib", ".pac", ".pfs", ".int", ".paz",
    ".ps3", ".pck", ".warc", ".war", ".cpk", ".mpk", ".nsa", ".ks", ".txt",
    ".exe", ".dll",
}


def slug(text: str, limit: int = 48) -> str:
    keep = re.sub(r"[^\w\u3040-\u30ff\u4e00-\u9fff\- .]+", "", text or "").strip(" .")
    keep = re.sub(r"\s+", " ", keep)
    return keep[:limit].strip(" .") or "untitled"


def find_aria2c() -> str:
    for name in ("aria2c", "aria2c.exe"):
        found = shutil.which(name)
        if found:
            return found
    raise SystemExit("aria2c not found on PATH")


def find_7z() -> str:
    for name in ("7z", "7za", "7z.exe"):
        found = shutil.which(name)
        if found:
            return found
    for cand in (r"C:\Program Files\7-Zip\7z.exe", r"C:\Program Files (x86)\7-Zip\7z.exe"):
        if Path(cand).exists():
            return cand
    raise SystemExit("7z not found")


def expected_bytes(item: dict) -> int:
    if item.get("bytes"):
        return int(item["bytes"])
    return int(round(float(item["size_mb"]) * 1024 * 1024))


def size_matches(actual: int, want: int, tol: float = 0.01) -> bool:
    if want <= 0 or actual <= 0:
        return False
    return abs(actual - want) / want < tol


def download_item(item: dict, aria_exe: str, skip_download: bool = False) -> dict:
    row = item["row"]
    title = item["title"]
    folder = DL_ROOT / f"{row:03d}-{slug(title)}"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / item["filename"]
    ctl = dest.with_name(dest.name + ".aria2")
    want = expected_bytes(item)

    if dest.exists() and not ctl.exists() and size_matches(dest.stat().st_size, want):
        return {
            "status": "skip",
            "path": str(dest),
            "bytes": dest.stat().st_size,
            "expected_bytes": want,
            "error": None,
        }

    if skip_download:
        return {
            "status": "missing" if not dest.exists() else "incomplete",
            "path": str(dest),
            "bytes": dest.stat().st_size if dest.exists() else 0,
            "expected_bytes": want,
            "error": "skip-download enabled",
        }

    cmd = [
        aria_exe,
        "--continue=true",
        "--max-connection-per-server=8",
        "--split=8",
        "--min-split-size=8M",
        "--max-tries=8",
        "--retry-wait=5",
        "--timeout=60",
        "--auto-file-renaming=false",
        "--allow-overwrite=false",
        "--file-allocation=none",
        "--summary-interval=30",
        "--console-log-level=warn",
        "--referer=https://www.shinnku.com/",
        f"--dir={dest.parent}",
        f"--out={dest.name}",
        item["url"],
    ]
    t0 = time.time()
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=2400,
        )
        elapsed = round(time.time() - t0, 1)
    except subprocess.TimeoutExpired:
        return {
            "status": "timeout",
            "path": str(dest),
            "bytes": dest.stat().st_size if dest.exists() else 0,
            "expected_bytes": want,
            "error": "aria2c timeout after 2400s",
        }

    actual = dest.stat().st_size if dest.exists() else 0
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()[-400:]
        return {
            "status": "fail",
            "path": str(dest),
            "bytes": actual,
            "expected_bytes": want,
            "elapsed_s": elapsed,
            "error": f"rc={proc.returncode}: {err}",
        }
    if not size_matches(actual, want):
        return {
            "status": "size_mismatch",
            "path": str(dest),
            "bytes": actual,
            "expected_bytes": want,
            "elapsed_s": elapsed,
            "error": f"got {actual}, want ~{want}",
        }
    return {
        "status": "ok",
        "path": str(dest),
        "bytes": actual,
        "expected_bytes": want,
        "elapsed_s": elapsed,
        "error": None,
    }


def extract_item(item: dict, archive_path: Path, sz_exe: str, force: bool = False, skip_extract: bool = False) -> dict:
    row = item["row"]
    title = item["title"]
    dest = EXTRACT_ROOT / f"{row:03d}-{slug(title)}"

    if dest.exists() and not force:
        existing_files = [p for p in dest.rglob("*") if p.is_file()]
        if existing_files:
            return {
                "status": "skip",
                "dir": str(dest),
                "file_count": len(existing_files),
                "error": None,
            }

    if skip_extract:
        return {
            "status": "skipped-flag",
            "dir": str(dest),
            "file_count": 0,
            "error": "skip-extract enabled",
        }

    if not archive_path.exists():
        return {
            "status": "missing-archive",
            "dir": str(dest),
            "file_count": 0,
            "error": f"archive not found: {archive_path}",
        }

    dest.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    try:
        proc = subprocess.run(
            [sz_exe, "x", str(archive_path), f"-o{dest}", "-y"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=900,
        )
        elapsed = round(time.time() - t0, 1)
    except subprocess.TimeoutExpired:
        return {
            "status": "timeout",
            "dir": str(dest),
            "file_count": sum(1 for p in dest.rglob("*") if p.is_file()),
            "error": "7z timeout after 900s",
        }

    files = [p for p in dest.rglob("*") if p.is_file()]
    if proc.returncode not in (0, 1):
        err = (proc.stderr or proc.stdout or "").strip()[-400:]
        return {
            "status": "fail",
            "dir": str(dest),
            "file_count": len(files),
            "elapsed_s": elapsed,
            "error": f"rc={proc.returncode}: {err}",
        }
    warn = None
    if proc.returncode == 1:
        warn = (proc.stderr or proc.stdout or "").strip()[-250:]
    return {
        "status": "ok" if proc.returncode == 0 else "warn",
        "dir": str(dest),
        "file_count": len(files),
        "elapsed_s": elapsed,
        "error": warn,
    }


def score_text(text: str) -> dict[str, Any]:
    if not text:
        return {
            "chars": 0, "han": 0, "kana": 0, "common_zh": 0,
            "simp": 0, "trad": 0, "half_kana": 0, "odd": 0,
            "zh_density": 0.0, "kana_ratio": 0.0, "lang": "empty",
        }
    n = len(text)
    han = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    kana = sum(1 for c in text if "\u3040" <= c <= "\u30ff")
    half_kana = sum(1 for c in text if "\uff61" <= c <= "\uff9f")
    odd = sum(1 for c in text if "\U00020000" <= c <= "\U0003ffff" or "\ue000" <= c <= "\uf8ff")
    common_zh = sum(1 for c in text if c in COMMON_SIMP or c in COMMON_TRAD)
    simp = sum(1 for c in text if c in SIMPLIFIED_ONLY)
    trad = sum(1 for c in text if c in TRADITIONAL_ONLY)
    bad = text.count("\ufffd")

    zh_density = common_zh / max(han, 1)
    kana_ratio = kana / max(n, 1)
    han_ratio = han / max(n, 1)

    if bad > n * 0.05 or half_kana > max(20, n * 0.01) or odd > max(20, n * 0.02):
        lang = "mojibake"
    elif kana >= 30 and kana_ratio > 0.10:
        lang = "ja"
    elif common_zh >= 30 and zh_density >= 0.14 and kana_ratio < 0.03:
        if trad > simp * 2:
            lang = "zh-Hant"
        elif simp > trad * 2:
            lang = "zh-Hans"
        else:
            lang = "zh"
    elif han >= 40 and han_ratio > 0.15 and kana < 5 and zh_density >= 0.10:
        lang = "zh"
    else:
        lang = "unknown"

    return {
        "chars": n,
        "han": han,
        "kana": kana,
        "common_zh": common_zh,
        "simp": simp,
        "trad": trad,
        "half_kana": half_kana,
        "odd": odd,
        "bad": bad,
        "zh_density": round(zh_density, 3),
        "kana_ratio": round(kana_ratio, 3),
        "lang": lang,
    }


def best_decode_runs(blob: bytes, min_chars: int = 8) -> tuple[str, dict[str, Any], list[str]]:
    """Extract readable CJK runs from a binary/text blob across candidate encodings."""
    candidates: list[tuple[str, float, dict[str, Any], list[str]]] = []
    for enc in ("utf-8", "gb18030", "utf-16le", "big5", "cp932"):
        try:
            decoded = blob.decode(enc, errors="replace")
        except Exception:
            continue
        # Collect contiguous runs containing CJK/kana/punctuation (excluding control chars)
        runs = re.findall(
            r"[\u3000-\u30ff\u4e00-\u9fff\uff01-\uff5eA-Za-z0-9，。！？、「」『』【】…—·：“”‘’；：（）]{6,}",
            decoded,
        )
        # Keep runs that actually contain han or kana
        cjk_runs = [r for r in runs if re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", r)]
        joined = "\n".join(cjk_runs)
        if len(joined) < min_chars:
            continue
        sc = score_text(joined)
        # Compute quality score to rank the most plausible encoding
        if enc == "cp932" and sc["kana"] >= 20:
            q = sc["kana"] * 2.0 + sc["han"] * 0.5 - sc["bad"] * 10 - sc["half_kana"] * 5
        elif enc in ("utf-8", "gb18030", "big5", "utf-16le"):
            q = sc["common_zh"] * 3.0 + sc["han"] * 0.3 - sc["bad"] * 10 - sc["half_kana"] * 8 - sc["odd"] * 8
            if sc["kana"] > 0 and enc != "cp932":
                # Could still be UTF-8/UTF-16LE Japanese!
                q += sc["kana"] * 1.0
        else:
            q = 0.0
        candidates.append((enc, q, sc, cjk_runs[:12]))

    if not candidates:
        return "none", score_text(""), []
    candidates.sort(key=lambda x: x[1], reverse=True)
    best_enc, _, best_sc, samples = candidates[0]
    return best_enc, best_sc, samples


def read_magic(path: Path, n: int = 32) -> bytes:
    try:
        with path.open("rb") as f:
            return f.read(n)
    except OSError:
        return b""


def identify_engine(files: list[Path], root: Path) -> list[str]:
    names_lower = {p.name.lower() for p in files}
    exts_lower = {p.suffix.lower() for p in files}
    engines: list[str] = []

    if ".xp3" in exts_lower or ".ks" in exts_lower or any(p.name.lower().startswith("krkr") for p in files):
        engines.append("Kirikiri/KAG")
    if "script.pak" in names_lower or "script.chs" in names_lower or "script.pk2" in names_lower or ".nps" in exts_lower or ".npa" in exts_lower:
        engines.append("Nitroplus")
    if "seen.txt" in names_lower or "gameexe.ini" in names_lower or "reallive.exe" in names_lower or "reallive_cn.exe" in names_lower or "siglusengine.exe" in names_lower or "scene.pck" in names_lower:
        if "scene.pck" in names_lower or "siglusengine.exe" in names_lower:
            engines.append("SiglusEngine")
        else:
            seen_files = [p for p in files if p.name.lower() == "seen.txt"]
            if seen_files:
                hd = read_magic(seen_files[0], 16)
                if hd.startswith(b"PACL") or hd.startswith(b"PACK"):
                    engines.append("AVG32")
                else:
                    engines.append("RealLive")
            else:
                engines.append("RealLive/AVG32")
    if "vmes.arc" in names_lower or "mes.arc" in names_lower or ".mes" in exts_lower:
        engines.append("AI5WIN")
    if "nscript.dat" in names_lower or "0.txt" in names_lower or "00.txt" in names_lower or "arc.nsa" in names_lower:
        engines.append("NScripter")
    if ".afs" in exts_lower or "file.dir" in names_lower or "init.bin" in names_lower:
        engines.append("KID(AFS)")
    if ".gsc" in exts_lower or ".xfl" in exts_lower:
        engines.append("Liar-soft")
    if ".cpz" in exts_lower or ".ps3" in exts_lower:
        engines.append("CMVS")
    if ".pfs" in exts_lower:
        engines.append("Artemis")
    if ".int" in exts_lower:
        engines.append("CatSystem2")
    if ".paz" in exts_lower:
        engines.append("minori(PAZ)")
    if ".lib" in exts_lower and any("malie" in p.name.lower() for p in files):
        engines.append("Malie")
    if ".pac" in exts_lower and not engines:
        engines.append("PAC-container")
    if ".warc" in exts_lower or ".war" in exts_lower:
        engines.append("ShiinaRio")
    if "data.bin" in names_lower and not engines:
        engines.append("Custom/BIN")
    if not engines:
        engines.append("Unknown")
    return engines


def probe_nitroplus_pak(path: Path) -> dict[str, Any] | None:
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    streams: list[bytes] = []
    if raw[:5] == b"ARCVE":
        try:
            import engine_nitroplus as N
            recs = N.pk2_records(raw)
            streams = [b for b in recs[:40]]
        except Exception:
            pass
    if not streams:
        pos = 0
        limit = min(len(raw), 16 * 1024 * 1024)
        while pos + 2 < limit and len(streams) < 40:
            if raw[pos] == 0x78 and raw[pos + 1] in (0x01, 0x9C, 0xDA):
                try:
                    dec = zlib.decompress(raw[pos:])
                    if len(dec) >= 64:
                        streams.append(dec)
                    pos += 2
                    continue
                except zlib.error:
                    pass
            pos += 1
    if not streams:
        return None
    combined = b"\n".join(streams[:25])
    enc, sc, samples = best_decode_runs(combined)
    return {
        "method": "nitroplus-zlib/pk2",
        "file": path.name,
        "streams_sampled": len(streams),
        "encoding": enc,
        "score": sc,
        "samples": samples[:6],
    }


def probe_xp3(path: Path) -> dict[str, Any] | None:
    try:
        import engine_kirikiri as K
        info = K.probe(path)
        raw = path.read_bytes()
        entries = K.read_index(raw)
        ks_entries = [e for e in entries if e["name"].lower().endswith((".ks", ".txt", ".tjs"))]
        texts: list[bytes] = []
        for e in ks_entries[:15]:
            try:
                texts.append(K.extract_entry(raw, e))
            except Exception:
                pass
        if texts:
            enc, sc, samples = best_decode_runs(b"\n".join(texts))
            return {
                "method": "kirikiri-xp3",
                "file": path.name,
                "entries": len(entries),
                "script_entries": len(ks_entries),
                "encoding": enc,
                "score": sc,
                "samples": samples[:6],
            }
        return {
            "method": "kirikiri-xp3-encrypted-or-no-text",
            "file": path.name,
            "probe_info": info,
            "encoding": "encrypted",
            "score": score_text(""),
            "samples": [],
        }
    except Exception as exc:
        return {
            "method": "kirikiri-xp3-failed",
            "file": path.name,
            "error": str(exc)[:200],
            "encoding": "encrypted",
            "score": score_text(""),
            "samples": [],
        }


def probe_ai5_arc(path: Path) -> dict[str, Any] | None:
    try:
        import engine_ai5 as A
        arc = A.Ai5Arc(path)
        blobs = []
        for name in arc.names()[:25]:
            if name.lower().endswith(".mes"):
                try:
                    blobs.append(arc.extract(name))
                except Exception:
                    pass
        if not blobs:
            return None
        combined = b"\x00".join(blobs)
        enc, sc, samples = best_decode_runs(combined)
        return {
            "method": "ai5win-arc",
            "file": path.name,
            "entries": len(arc.names()),
            "encoding": enc,
            "score": sc,
            "samples": samples[:6],
        }
    except Exception as exc:
        return {
            "method": "ai5win-arc-failed",
            "file": path.name,
            "error": str(exc)[:200],
            "encoding": "unknown",
            "score": score_text(""),
            "samples": [],
        }


def probe_reallive(path: Path) -> dict[str, Any] | None:
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    head = raw[:32]
    if head.startswith((b"PACL", b"PACK", b"Reallive")):
        # Try zlib/raw scan or avg32/reallive
        enc, sc, samples = best_decode_runs(raw[:4 * 1024 * 1024])
        return {
            "method": f"reallive/avg32-header({head[:8]!r})",
            "file": path.name,
            "encoding": enc,
            "score": sc,
            "samples": samples[:6],
        }
    try:
        import engine_reallive as R
        recs = R.extract(path)
        if recs:
            joined = "\n".join(r.get("text", "") for r in recs[:300] if r.get("text"))
            sc = score_text(joined)
            return {
                "method": "engine_reallive",
                "file": path.name,
                "records": len(recs),
                "encoding": "cp932/reallive",
                "score": sc,
                "samples": [r["text"] for r in recs[:8] if r.get("text")],
            }
    except Exception:
        pass
    enc, sc, samples = best_decode_runs(raw[:4 * 1024 * 1024])
    return {
        "method": "seen-raw-scan",
        "file": path.name,
        "encoding": enc,
        "score": sc,
        "samples": samples[:6],
    }


def probe_nscripter(path: Path) -> dict[str, Any] | None:
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if path.name.lower() == "nscript.dat":
        decoded = bytes(b ^ 0x84 for b in raw[:2 * 1024 * 1024])
        enc, sc, samples = best_decode_runs(decoded)
        return {
            "method": "nscript-xor84",
            "file": path.name,
            "encoding": enc,
            "score": sc,
            "samples": samples[:6],
        }
    enc, sc, samples = best_decode_runs(raw[:2 * 1024 * 1024])
    return {
        "method": "nscript-txt",
        "file": path.name,
        "encoding": enc,
        "score": sc,
        "samples": samples[:6],
    }


def probe_afs(path: Path) -> dict[str, Any] | None:
    size = path.stat().st_size
    if size == 0:
        return {
            "method": "afs-empty",
            "file": path.name,
            "bytes": 0,
            "encoding": "empty",
            "score": score_text(""),
            "samples": [],
        }
    try:
        with path.open("rb") as f:
            head = f.read(64)
            if head[:4] not in (b"AFS\0", b"AFS2"):
                f.seek(0)
                chunk = f.read(4 * 1024 * 1024)
                enc, sc, samples = best_decode_runs(chunk)
                return {
                    "method": "afs-non-standard",
                    "file": path.name,
                    "bytes": size,
                    "magic": head[:16].hex(),
                    "encoding": enc,
                    "score": sc,
                    "samples": samples[:6],
                }
            count = struct.unpack_from("<I", head, 4)[0]
            toc_bytes = min(count, 4096) * 8
            f.seek(8)
            toc = f.read(toc_bytes)
            chunks: list[bytes] = []
            for i in range(min(count, 60)):
                if (i + 1) * 8 > len(toc):
                    break
                off, sz = struct.unpack_from("<II", toc, i * 8)
                if off > 0 and 64 <= sz <= 512 * 1024 and off + sz <= size:
                    f.seek(off)
                    chunks.append(f.read(sz))
            enc, sc, samples = best_decode_runs(b"\n".join(chunks[:30]))
            return {
                "method": "afs-entries",
                "file": path.name,
                "bytes": size,
                "entries": count,
                "encoding": enc,
                "score": sc,
                "samples": samples[:6],
            }
    except Exception as exc:
        return {
            "method": "afs-error",
            "file": path.name,
            "error": str(exc)[:200],
            "encoding": "unknown",
            "score": score_text(""),
            "samples": [],
        }


def probe_generic_binary(path: Path, max_bytes: int = 8 * 1024 * 1024) -> dict[str, Any]:
    try:
        with path.open("rb") as f:
            raw = f.read(max_bytes)
    except OSError as exc:
        return {"method": "read-error", "file": path.name, "error": str(exc), "encoding": "none", "score": score_text(""), "samples": []}

    # Check if zlib streams live inside
    zstreams: list[bytes] = []
    pos = 0
    while pos + 2 < min(len(raw), 4 * 1024 * 1024) and len(zstreams) < 15:
        if raw[pos] == 0x78 and raw[pos + 1] in (0x01, 0x9C, 0xDA):
            try:
                dec = zlib.decompress(raw[pos:])
                if len(dec) >= 48:
                    zstreams.append(dec)
                pos += 2
                continue
            except zlib.error:
                pass
        pos += 1
    if zstreams:
        enc_z, sc_z, smp_z = best_decode_runs(b"\n".join(zstreams))
        if sc_z["common_zh"] >= 15 or sc_z["kana"] >= 20:
            return {
                "method": "generic-zlib-probe",
                "file": path.name,
                "streams_sampled": len(zstreams),
                "encoding": enc_z,
                "score": sc_z,
                "samples": smp_z[:6],
            }

    enc, sc, samples = best_decode_runs(raw)
    return {
        "method": "generic-raw-probe",
        "file": path.name,
        "encoding": enc,
        "score": sc,
        "samples": samples[:6],
    }


def verify_extracted(item: dict, extract_dir: Path) -> dict[str, Any]:
    files = sorted((p for p in extract_dir.rglob("*") if p.is_file()), key=lambda p: p.stat().st_size, reverse=True)
    total_bytes = sum(p.stat().st_size for p in files)
    engines = identify_engine(files, extract_dir)

    largest_files = []
    for p in files[:12]:
        rel = str(p.relative_to(extract_dir))
        sz = p.stat().st_size
        hd = read_magic(p, 16)
        largest_files.append({
            "path": rel,
            "bytes": sz,
            "size_mb": round(sz / (1024 * 1024), 2),
            "magic_hex": hd[:8].hex(),
            "magic_ascii": "".join(chr(b) if 32 <= b < 127 else "." for b in hd[:12]),
        })

    # Feature / localization files
    feature_files: list[dict[str, Any]] = []
    for p in files:
        rel = str(p.relative_to(extract_dir))
        name_l = p.name.lower()
        is_cjk_name = bool(CJK_RE.search(p.name)) and p.suffix.lower() in {".exe", ".xp3", ".pak", ".txt", ".dll", ".dat", ".bat", ".cmd"}
        is_patch_hint = bool(PATCH_HINT_RE.search(p.name))
        is_special = name_l in {"seen.txt", "mac.afs", "etc.afs", "script.pak", "script.chs", "script.pk2", "nscript.dat", "0.txt", "00.txt", "vmes.arc", "mes.arc", "scene.pck"}
        if is_cjk_name or is_patch_hint or is_special:
            feature_files.append({
                "path": rel,
                "bytes": p.stat().st_size,
                "magic_ascii": "".join(chr(b) if 32 <= b < 127 else "." for b in read_magic(p, 12)),
            })

    # Explicit mac.afs / .afs inventory (especially for Remember 11)
    afs_files = [
        {"path": str(p.relative_to(extract_dir)), "bytes": p.stat().st_size}
        for p in files if p.suffix.lower() == ".afs"
    ]

    # Run targeted probes on scripts, containers, and key exes
    probes: list[dict[str, Any]] = []

    # 1. Loose text/script files (prefer .ks/.nps/.txt, skip tiny readme if huge scripts exist)
    loose_scripts = [
        p for p in files
        if p.suffix.lower() in {".ks", ".nps", ".scn", ".tjs", ".txt", ".ast", ".rpy"}
        and p.name.lower() != "seen.txt"
        and p.stat().st_size >= 512
    ]
    # Sample top 8 loose scripts combined
    if loose_scripts:
        sample_bytes = b"\n".join(p.read_bytes()[:256 * 1024] for p in loose_scripts[:10])
        enc, sc, samples = best_decode_runs(sample_bytes)
        probes.append({
            "method": "loose-text-scripts",
            "file": f"{len(loose_scripts)} files (top: {loose_scripts[0].name})",
            "encoding": enc,
            "score": sc,
            "samples": samples[:6],
        })

    # 2. Container probes
    for p in files:
        nl = p.name.lower()
        ext = p.suffix.lower()
        if nl in {"script.pak", "script.chs", "script.pk2"} or (ext in {".pak", ".pk2", ".chs"} and p.stat().st_size > 1024):
            res = probe_nitroplus_pak(p)
            if res:
                probes.append(res)
        elif ext == ".xp3":
            res = probe_xp3(p)
            if res:
                probes.append(res)
        elif nl in {"vmes.arc", "mes.arc"}:
            res = probe_ai5_arc(p)
            if res:
                probes.append(res)
        elif nl == "seen.txt":
            res = probe_reallive(p)
            if res:
                probes.append(res)
        elif nl in {"nscript.dat", "0.txt", "00.txt"}:
            res = probe_nscripter(p)
            if res:
                probes.append(res)
        elif ext == ".afs" and p.stat().st_size > 0 and nl in {"mac.afs", "etc.afs", "script.afs"}:
            res = probe_afs(p)
            if res:
                probes.append(res)
        elif ext == ".afs" and nl == "mac.afs" and p.stat().st_size == 0:
            probes.append({
                "method": "afs-empty",
                "file": str(p.relative_to(extract_dir)),
                "bytes": 0,
                "encoding": "empty",
                "score": score_text(""),
                "samples": [],
            })

    # 3. Fallback: probe largest .exe / .dat / .bin / .pac / .arc / .pfs / .gsc / .cpz / .lib if we still don't have a clear Chinese/Japanese script verdict
    has_clear_script = any(
        p["score"]["lang"] in ("zh", "zh-Hans", "zh-Hant", "ja") and (p["score"]["common_zh"] >= 40 or p["score"]["kana"] >= 40)
        and p["method"] != "loose-text-scripts"
        for p in probes
    )
    if not has_clear_script:
        candidates = [
            p for p in files
            if p.suffix.lower() in {".exe", ".dat", ".bin", ".pac", ".arc", ".pfs", ".gsc", ".cpz", ".lib", ".int", ".paz", ".pck", ".warc", ".war", ".nsa"}
            and p.stat().st_size > 1024
        ]
        # Prefer patch/chs/cn executables and data packages
        candidates.sort(key=lambda p: (0 if PATCH_HINT_RE.search(p.name) else 1, -p.stat().st_size))
        for p in candidates[:5]:
            res = probe_generic_binary(p)
            res["file"] = str(p.relative_to(extract_dir))
            probes.append(res)

    # Determine final verdict
    zh_probes = [p for p in probes if p["score"]["lang"] in ("zh", "zh-Hans", "zh-Hant") and p["score"]["common_zh"] >= 30]
    ja_probes = [p for p in probes if p["score"]["lang"] == "ja" and p["score"]["kana"] >= 30]
    enc_probes = [p for p in probes if p.get("encoding") == "encrypted"]
    has_patch_artifacts = any(PATCH_HINT_RE.search(f["path"]) or CJK_RE.search(Path(f["path"]).name) for f in feature_files)
    mac_zero = any(Path(a["path"]).name.lower() == "mac.afs" and a["bytes"] == 0 for a in afs_files)

    # Distinguish loose readme/manual txt vs real script container
    script_zh = [p for p in zh_probes if p["method"] != "loose-text-scripts" or p["score"]["chars"] > 15000]
    script_ja = [p for p in ja_probes if p["method"] != "loose-text-scripts" or p["score"]["chars"] > 15000]

    if mac_zero and not script_zh:
        verdict = "残缺包"
        verdict_reason = "关键脚本包 mac.afs 为 0 字节，且未探测到可直抽中文剧本"
    elif script_zh:
        # Check if the Chinese comes from a real script container/loose script vs only an exe
        non_exe_zh = [p for p in script_zh if not str(p.get("file", "")).lower().endswith(".exe")]
        if non_exe_zh:
            best = max(non_exe_zh, key=lambda p: p["score"]["common_zh"])
            verdict = "真·可直抽中文熟肉"
            verdict_reason = f"在 {best['file']} ({best['method']}, {best['encoding']}) 检出高密度中文 ({best['score']['lang']}, common_zh={best['score']['common_zh']}, zh_density={best['score']['zh_density']})"
        else:
            best = max(script_zh, key=lambda p: p["score"]["common_zh"])
            verdict = "带加密壳中文补丁"
            verdict_reason = f"仅在可执行文件 {best['file']} 检出中文文本 (common_zh={best['score']['common_zh']})，外部脚本包未见明文中文"
    elif enc_probes and has_patch_artifacts:
        verdict = "带加密壳中文补丁"
        verdict_reason = "存在汉化补丁/中文特征文件，但脚本封包加密或不可直读"
    elif script_ja and not has_patch_artifacts:
        best = max(script_ja, key=lambda p: p["score"]["kana"])
        verdict = "假熟肉实为日文生肉"
        verdict_reason = f"脚本 {best['file']} ({best['method']}, {best['encoding']}) 检出纯日文假名 (kana={best['score']['kana']}, kana_ratio={best['score']['kana_ratio']})，无汉化特征"
    elif script_ja and has_patch_artifacts:
        best = max(script_ja, key=lambda p: p["score"]["kana"])
        verdict = "带加密壳中文补丁"
        verdict_reason = f"存在汉化特征文件，但直接解包的容器 {best['file']} 仍为日文 (kana={best['score']['kana']})，可能汉化文本在补丁壳/exe/外挂包中"
    elif has_patch_artifacts:
        verdict = "带加密壳中文补丁"
        verdict_reason = "存在汉化特征文件，但未直接解出明文脚本，需进一步逆向或挂钩解包"
    elif zh_probes:
        best = max(zh_probes, key=lambda p: p["score"]["common_zh"])
        verdict = "真·可直抽中文熟肉"
        verdict_reason = f"在 {best['file']} 检出中文 ({best['score']['lang']}, common_zh={best['score']['common_zh']})"
    else:
        verdict = "待人工复核"
        verdict_reason = "未探测到明显中文或日文剧本流，可能使用未知自定义压缩/加密"

    return {
        "file_count": len(files),
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / (1024 * 1024), 2),
        "engines": engines,
        "largest_files": largest_files,
        "feature_files": feature_files[:30],
        "afs_files": afs_files,
        "probes": probes,
        "verdict": verdict,
        "verdict_reason": verdict_reason,
    }


def load_verify() -> list[dict]:
    if VERIFY_JSON.exists():
        try:
            return json.loads(VERIFY_JSON.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return []
    return []


def save_verify(records: list[dict]) -> None:
    VERIFY_JSON.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Download, extract, and verify shinnku zh candidates")
    parser.add_argument("--rows", type=str, default="", help="Comma-separated row numbers, e.g. 71,96,107")
    parser.add_argument("--limit", type=int, default=0, help="Process at most N candidates")
    parser.add_argument("--skip-download", action="store_true")
    parser.add_argument("--skip-extract", action="store_true")
    parser.add_argument("--force-extract", action="store_true")
    args = parser.parse_args()

    candidates = json.loads(CANDIDATES_JSON.read_text(encoding="utf-8"))
    if args.rows:
        want_order = [int(x.strip()) for x in args.rows.split(",") if x.strip()]
        by_row = {c["row"]: c for c in candidates}
        selected = [by_row[r] for r in want_order if r in by_row]
        missing = [r for r in want_order if r not in by_row]
        if missing:
            print(f"[WARN] rows not found in candidates JSON: {missing}", flush=True)
    else:
        selected = candidates

    if args.limit > 0:
        selected = selected[: args.limit]

    aria_exe = find_aria2c()
    sz_exe = find_7z()
    DL_ROOT.mkdir(parents=True, exist_ok=True)
    EXTRACT_ROOT.mkdir(parents=True, exist_ok=True)

    existing = load_verify()
    by_row_idx = {r["row"]: i for i, r in enumerate(existing)}

    print(f"Processing {len(selected)} candidates (aria2c={aria_exe}, 7z={sz_exe})", flush=True)

    for idx, item in enumerate(selected, 1):
        row = item["row"]
        title = item["title"]
        print(f"\n=== [{idx}/{len(selected)}] row={row:03d} {title} ({item['size_mb']} MB) ===", flush=True)

        dl = download_item(item, aria_exe, skip_download=args.skip_download)
        print(f"  [download] {dl['status']} ({dl.get('bytes', 0):,} B) {dl.get('error') or ''}", flush=True)

        archive_path = Path(dl["path"])
        if dl["status"] in ("ok", "skip") or (args.skip_download and archive_path.exists()):
            ext = extract_item(item, archive_path, sz_exe, force=args.force_extract, skip_extract=args.skip_extract)
            print(f"  [extract]  {ext['status']} files={ext.get('file_count', 0)} {ext.get('error') or ''}", flush=True)
        else:
            ext = {"status": "skipped-dl-failed", "dir": str(EXTRACT_ROOT / f"{row:03d}-{slug(title)}"), "file_count": 0, "error": dl.get("error")}

        extract_dir = Path(ext["dir"])
        if ext["file_count"] > 0 and extract_dir.exists():
            ver = verify_extracted(item, extract_dir)
            print(f"  [verify]   engines={ver['engines']} verdict={ver['verdict']} -> {ver['verdict_reason']}", flush=True)
        else:
            ver = {
                "file_count": 0,
                "total_bytes": 0,
                "total_mb": 0.0,
                "engines": [],
                "largest_files": [],
                "feature_files": [],
                "afs_files": [],
                "probes": [],
                "verdict": "残缺包" if dl["status"] not in ("ok", "skip") else "解压失败",
                "verdict_reason": ext.get("error") or dl.get("error") or "无解压文件",
            }

        entry = {
            "row": row,
            "title": title,
            "group": item.get("group"),
            "filename": item["filename"],
            "size_mb": item["size_mb"],
            "url": item["url"],
            "download": dl,
            "extract": ext,
            "verify": ver,
            "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        if row in by_row_idx:
            existing[by_row_idx[row]] = entry
        else:
            by_row_idx[row] = len(existing)
            existing.append(entry)
        save_verify(existing)

    print("\n=== SUMMARY ===", flush=True)
    print(f"{'Row':>4} | {'Title':<28} | {'DL':<6} | {'Ext':<6} | {'Engine':<18} | {'Verdict':<16}", flush=True)
    print("-" * 96, flush=True)
    for item in selected:
        r = existing[by_row_idx[item["row"]]]
        eng = ",".join(r["verify"]["engines"][:2]) or "-"
        print(
            f"{r['row']:>4} | {r['title'][:28]:<28} | {r['download']['status']:<6} | "
            f"{r['extract']['status']:<6} | {eng[:18]:<18} | {r['verify']['verdict']}",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
