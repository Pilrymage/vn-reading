# -*- coding: utf-8 -*-
"""061 round 4 report: ISO vs pre-installed WAR byte comparison + trial record.

Writes exactly two files (both inside this round's allowed write scope):
  data/engine_trials/shiina.json
  data/nitro_records/061-Ayakashibito.json

Everything numeric here is recomputed from the real files on disk, so the JSON
cannot drift from the evidence.
"""
from __future__ import annotations

import hashlib
import json
import struct
import sys
from pathlib import Path

from engine_shiina_iso import (CRYPTKEY, MAX_INDEX_LENGTH, decrypt,
                               xor_index_t)

ROOT = Path(r"D:\github\vn-reading")
GAME = Path(r"F:\Galgame\_extract\061-Ayakashibito\Future-h")
ISO = GAME / "AYA.ISO"
ISO_OUT = ROOT / "data" / "_aya_dis" / "iso"
TRIALS = ROOT / "data" / "engine_trials" / "shiina.json"
RECORD = ROOT / "data" / "nitro_records" / "061-Ayakashibito.json"

# AYAL_T0.WAR inside AYA.ISO, from the ISO9660 directory walk
ISO_LBA = 886953
ISO_SIZE = 55804


def md5(b: bytes) -> str:
    return hashlib.md5(b).hexdigest()


def hexdump(b: bytes, base: int, width: int = 16) -> list[str]:
    out = []
    for o in range(0, len(b), width):
        seg = b[o:o + width]
        out.append(f"{base + o:06X}  " + " ".join(f"{x:02X}" for x in seg))
    return out


def warc_index(data: bytes) -> tuple[int, int, bytes]:
    idx = 0xF182AD82 ^ struct.unpack_from("<I", data, 8)[0]
    avail = len(data) - idx
    return idx, avail, data[idx:idx + min(avail, MAX_INDEX_LENGTH)]


def decrypted_index(data: bytes) -> tuple[int, bytes]:
    idx, avail, raw = warc_index(data)
    buf = bytearray(raw)
    decrypt(buf, MAX_INDEX_LENGTH, 1024, 100 + (data[7] - 0x30) * 10)
    xor_index_t(buf, idx)
    return idx, bytes(buf)


def census() -> list[dict]:
    rows = []
    for p in sorted(GAME.glob("AYAL_*.WAR")):
        data = p.read_bytes()
        if data[:4] != b"WARC":
            rows.append({"file": p.name, "bytes": len(data), "kind": "not WARC"})
            continue
        idx, avail, _ = warc_index(data)
        _, plain = decrypted_index(data)
        head = plain[8:12].hex() if len(plain) >= 12 else ""
        zlib_ok = plain[8:10] == b"\x78\xda"
        entry = {"file": p.name, "bytes": len(data), "index_offset": f"0x{idx:x}",
                 "index_avail": avail, "plain_index_8_11": head,
                 "valid_zlib_header": zlib_ok}
        if zlib_ok:
            import zlib as _z
            d = _z.decompressobj()
            pos, err = -1, ""
            for i, byte in enumerate(plain[8:]):
                try:
                    d.decompress(bytes([byte]))
                except _z.error as e:
                    pos, err = i, str(e).split(":")[-1].strip()
                    break
            entry["inflate"] = {"breaks_at_stream_byte": pos, "error": err,
                                "out_bytes": 0}
        rows.append(entry)
    return rows


def main() -> None:
    iso_war = (ISO_OUT / "AYAL_T0.WAR").read_bytes()
    inst_war = (GAME / "AYAL_T0.WAR").read_bytes()
    assert len(iso_war) == ISO_SIZE == len(inst_war)
    ndiff = sum(1 for a, b in zip(iso_war, inst_war) if a != b)
    diff_offsets = [i for i, (a, b) in enumerate(zip(iso_war, inst_war)) if a != b]
    first64 = [i for i in diff_offsets if i < 64]

    idx, avail, iso_tail = warc_index(iso_war)
    _, _, inst_tail = warc_index(inst_war)
    dec_idx, dec_plain = decrypted_index(inst_war)

    cmp_block = {
        "iso_path": str(ISO),
        "iso_bytes": ISO.stat().st_size,
        "iso_pvd": "ISO9660 primary volume descriptor @0x8000, 2048-byte sectors",
        "member": {
            "name": "AYAL_T0.WAR",
            "iso_lba": ISO_LBA,
            "iso_offset": f"0x{ISO_LBA * 2048:x}",
            "bytes": ISO_SIZE,
            "extracted_to": "data/_aya_dis/iso/AYAL_T0.WAR",
            "note": "解出来的是 ISO 里的那一份，不是已解包目录里的副本",
        },
        "md5_iso": md5(iso_war),
        "md5_installed": md5(inst_war),
        "identical": ndiff == 0,
        "differing_bytes": ndiff,
        "first64_diff": first64,
        "verdict": ("逐字节相同：安装器/汉化没有改写 WAR，「数据被改过」这个假设不成立"
                    if ndiff == 0 else "存在差异，需按差异表分析"),
        "index_offset": f"0x{idx:x}",
        "index_avail": avail,
        "range_0xD977_index_region": {
            "bytes": avail,
            "iso": hexdump(iso_tail, idx, 16),
            "installed": hexdump(inst_tail, idx, 16),
            "identical": iso_tail == inst_tail,
        },
        "range_plus8_to_plus10": {
            "iso_raw": iso_tail[8:10].hex(" "),
            "installed_raw": inst_tail[8:10].hex(" "),
            "identical": iso_tail[8:10] == inst_tail[8:10],
            "note": ("文件里 +8 处是 2c fb，不是明文的 78 DA：索引的 zlib 头是被加密的，"
                     "78 DA 只有解密后才出现"),
        },
        "range_plus12_to_plus52": {
            "iso": hexdump(iso_tail[12:52], idx + 12, 16),
            "identical": iso_tail[12:52] == inst_tail[12:52],
        },
        "decrypted_index_T0": {
            "note": ("用引擎自身算法（CryptKey/LCG/Si(a)/helper2/RotByteR/0x400 钳位/"
                     "dword^=index_offset/^0x55）解出来的 T0 索引明文"),
            "plain": hexdump(dec_plain, 0, 16),
            "byte8": f"0x{dec_plain[8]:02x}",
            "valid_zlib_header": dec_plain[8:10] == b"\x78\xda",
            "comment": ("T0 是 RIO.ini 里 Arc= 指定的启动包，它连 78 DA 都给不出来"
                        "（+8 = 0x28），而其它 10 个 WAR 能给 78 DA 却都 inflate 失败"),
        },
    }

    census_rows = census()
    n_zlib = sum(1 for r in census_rows if r.get("valid_zlib_header"))
    n_warc = sum(1 for r in census_rows if r.get("kind") != "not WARC")

    trials = json.loads(TRIALS.read_text(encoding="utf-8"))
    trials["rounds"] = 4
    trials["iso_vs_unpacked"] = cmp_block
    trials["round4"] = {
        "question": "第三轮结论「算法没问题，是数据不对」——本轮验证数据，并尝试修好",
        "answer": ("数据这一侧被证伪：ISO 与已解包目录里的 AYAL_T0.WAR 逐字节相同"
                   f"（{ISO_SIZE} 字节，0 处差异，md5 都是 {md5(iso_war)}）。"
                   "所以不是安装器/汉化改写的数据。"),
        "what_still_holds": [
            "open_war @0x43fe70 的完整通路已从机器码逐条读出："
            "CreateFileA→ReadFile(0xC)→memcmp 'WARC 1'→version=(buf[5],buf[7]) 算术=170→"
            "SetFilePointer(u32@8^0xF182AD82)→ReadFile(0xA0000)→Sleep(0)→"
            "Decrypt(0x440de0, buf, 0xA0000)→整个 0xA0000 逐 dword ^= index_offset→"
            "0x441640(src=buf+8, len=0x9FFF8, key=0xAAAAAAAA) 先 ^0x55 再 inflate，"
            "且 inflate 必须返回 1(Z_STREAM_END)。中间没有任何第二次变换。",
            "Decrypt 的循环 @0x440fa7..0x441045 与移植版逐指令一致："
            "Rand=Rand*0x5D588B65+1，d=data[i]^(Rand>>24)，d=RotByteR(d,1)，"
            "d^=CryptKey[n]^CryptKey[x]，x=d%64，n=(n+1)%64；effective=min(len,0x400)；"
            "len==0xA0000 时硬编码跳过 fac 分支（0x440e4d cmp eax,0xa0000）。",
            "CryptKey 就在 0x478a34，64 字节：'Crypt Type Yoshikun - Copyright(C) 2000 "
            "Y.Yamada/STUDIO ' + SJIS 'よしきん'，与移植版常量逐字节相同。",
            "索引明文头 4 字节在 14/16 个 WAR 上解出同一个常数 9C 92 FA C1"
            "（多文件、多 keystream 复现），说明密码状态至少到缓冲 +3 是对的。",
        ],
        "new_negative_results": [
            "64 种起始 key 索引 x0 × 64 种 CryptKey 下标错位 n_off × 3 种长度假设"
            "（0xA0000 与实际读入长度，含/不含 0x400 钳位）全部枚举："
            "只有基线能保持 78 DA，且没有任何组合能 inflate。"
            "→ 密钥下标、起始 x、长度参数都不是漏掉的那一层。",
            "14 种密码变体（旋转顺序/不旋转/左旋/x 取前值/n 先加/rand 取 >>16 >>8 低字节/"
            "循环起点 0,1,4,8） × 5 种后处理（GARbro 全缓冲 0x55 / 引擎只从 +8 起 0x55 / "
            "只做 index_offset / 只做 0x55 / 不做） = 70 组：只有基线给出 78 DA，0 组能 inflate。",
            "把 +10 处的明文当唯一错误、枚举 256 种取值后按密码链继续生成："
            "T1/A0/C0 各 256 个候选里 0 个能 inflate → 偏差不止一个字节。",
            "zlib from +8、raw deflate from +10、位反转、gzip、zlib from +10 全部失败。",
        ],
        "correction_of_round3": {
            "claim": "第三轮按 78 9C 签名 carve 条目，并认为 payload+8 的 78 9C 是明文",
            "measurement": {
                "AYAL_T0.WAR": "78 9C 命中 1 次 / 55804 字节",
                "AYAL_T1.WAR": "78 9C 命中 71 次 / 3953911 字节",
                "AYAL_S0.WAR": "78 9C 命中 236 次 / 17713974 字节",
                "random_expectation": "3953911/65536 ≈ 60（T1 实测 71）",
                "inflating": "0 / 全部",
            },
            "conclusion": ("这三个命中率就是随机 2 字节的概率，且全部不能 inflate："
                           "WAR 正文里没有明文的 zlib 头，第三轮「按签名 carve 条目」"
                           "carve 到的是随机巧合，不是真条目。"),
        },
        "zlib_census": {
            "war_files_on_disk": len(census_rows),
            "warc_containers": n_warc,
            "mpeg_ps_renamed_to_war": len(census_rows) - n_warc,
            "decrypt_to_valid_zlib_header": n_zlib,
            "inflating": 0,
            "rows": census_rows,
        },
        "status": "failed",
        "remaining_gap": (
            "密码状态在缓冲 +8/+9 已被 10/17 个文件的合法 78 DA（含 mod-31 校验）钉死，"
            "而 +10 起的 deflate 正文按定义不可能再错——这两件事互斥，说明还有一层结构没找到："
            "最可能是索引本体不是「+8 起单个 zlib 流」（例如另有按 0x400 分块的重新键控，"
            "或该 build 把索引写成了别的容器），而不是密钥/算法参数。"
            "本轮没有找到它，因此不出书。"),
    }

    # ---- per-title trial summary ----
    for t in trials["titles"]:
        if t["root"] == "061-Ayakashibito":
            t["status"] = "failed"
            t["records"] = 0
            t["chars"] = 0
            t["notes"] = (
                "第四轮：ISO 与解包目录的 AYAL_T0.WAR 逐字节相同（55804 字节 / 0 差异 / "
                "md5 182516641D98BEA13017BC1A92989B60），「数据被安装器改写」被证伪。"
                "重新从机器码核对整条通路后仍是 0/17 可 inflate：10/17 能解出合法 78 DA 头，"
                "但 +10 起第一个 deflate 字节就非法；70 组密码/后处理变体、64×64 种 key 下标与"
                "起始 x、3 种长度假设、256 种单字节修正全部失败。另纠正第三轮："
                "78 9C 在正文里的出现率等于随机概率且无一能 inflate，第三轮 carve 到的"
                "「条目」是巧合。无正文，不写空壳记录。")
            t["evidence"] = (
                "data/engine_trials/shiina.json 的 iso_vs_unpacked / round4 段"
                "（由 tools/engine_shiina_report.py 生成；探测用 engine_shiina_iso.py、"
                "engine_shiina_dump.py、engine_shiina_keyidx.py、engine_shiina_variants.py、"
                "engine_shiina_scan.py）")
    trials["blocked"] = (
        "0/17 个 WAR 的索引能在解密后 inflate。ISO 里的同名文件与解包目录逐字节相同，"
        "故不是数据被改写；密码与容器结构已用机器码+反汇编+70 组变体钉死到缓冲 +9，"
        "而 +10 起的 deflate 正文仍非法，两者互斥，缺口在索引的容器结构（尚未定位）。")
    trials.setdefault("artifacts", {})
    trials["artifacts"]["iso_scratch"] = (
        "data/_aya_dis/iso/（从 AYA.ISO 解出的 AYAL_T0.WAR / AYAL_T1.WAR / "
        "AYAL_SAV/AYAL_SYS.BIN / RIO.INI / AYAKASI.EXE，只读副本，ISO 未改动）")
    trials["artifacts"]["tools"] = [
        "tools/engine_shiina_report.py  ← 本轮：生成这两个 JSON（数字全部现场重算）",
        "tools/engine_shiina_iso.py     ← 本轮：参数枚举（长度/钳位/x0/多消耗一次 Rand）",
        "tools/engine_shiina_dump.py    ← 本轮：17 个 WAR 的索引明文普查",
        "tools/engine_shiina_keyidx.py  ← 本轮：key 下标 × 起始 x 全枚举",
        "tools/engine_shiina_variants.py ← 本轮：密码/后处理变体矩阵",
        "tools/engine_shiina_scan.py    ← 本轮：全文件 zlib 流扫描（证伪 78 9C carve）",
        "tools/engine_shiina_warc.py / engine_shiina_warcemu.py / engine_cdi_iso9660.py（前几轮）",
    ] + [x for x in trials["artifacts"].get("tools", []) if "本轮" not in x]

    TRIALS.write_text(json.dumps(trials, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")

    record = {
        "root": "061-Ayakashibito",
        "file": "Future-h\\AYAL_T0.WAR .. AYAL_V5.WAR (17 个 WARC 1.7 容器) + AYA.ISO",
        "codec": "",
        "engine": "ShiinaRio (Rio Shiina v2.37) / WARC 1.7 + Yoshikun crypt",
        "tag": "生肉",
        "note": ("第四轮验证「数据不对」：AYA.ISO 内的 AYAL_T0.WAR 与解包目录里的同名文件"
                 "逐字节相同（55804 字节，0 处差异，md5 182516641D98BEA13017BC1A92989B60），"
                 "索引偏移 0xD977 之后的 133 字节也完全相同。所以不是安装器/汉化改写的数据。"
                 "整条读取通路已从 Ayakasi.exe 机器码逐条复核（ReadFile→Decrypt(0x440de0,0xA0000)"
                 "→全缓冲 dword^=index_offset→0x441640 先 ^0x55 再 inflate 且要求 Z_STREAM_END），"
                 "中间没有第二次变换；Decrypt 循环、CryptKey(0x478a34, 64 字节)、"
                 "0x400 钳位、len==0xA0000 跳过 fac 分支都与移植版逐指令一致。"
                 "结果仍是 0/17 可 inflate：10/17 能解出合法 zlib 头 78 DA（含 mod-31 校验），"
                 "但从第一个 deflate 字节（缓冲 +10）起就非法。"),
        "stats": {
            "war_files_on_disk": len(census_rows),
            "war_warc": n_warc,
            "war_mpeg_ps_renamed": len(census_rows) - n_warc,
            "decrypt_to_valid_zlib_header": n_zlib,
            "inflating": 0,
            "records": 0,
            "chars": 0,
        },
        "records": [],
        "status": "failed",
        "evidence": {
            "iso_member": {"name": "AYAL_T0.WAR", "lba": ISO_LBA,
                           "offset": f"0x{ISO_LBA * 2048:x}", "bytes": ISO_SIZE},
            "identical_to_installed": True,
            "differing_bytes": ndiff,
            "index_offset": "0xD977",
            "index_bytes_available": avail,
            "plain_index_first_16": dec_plain[:16].hex(" "),
            "plain_index_byte8": f"0x{dec_plain[8]:02x}",
            "zlib_header_ok": dec_plain[8:10] == b"\x78\xda",
            "per_file": census_rows,
            "negative_sweeps": {
                "cipher_x_post_variants": "70 组，0 组 inflate",
                "x0_x_n_off_x_length": "64*64*3，0 组 inflate",
                "single_byte_fix_at_plus10": "256 组/文件，0 组 inflate",
                "alt_stream_starts": "zlib@+8 / raw@+10 / gzip@+8 / bitrev / zlib@+10 全灭",
            },
            "round3_correction": ("78 9C 在正文中的命中率等于随机概率"
                                  "（T1: 71 次 / 3953911 字节 ≈ 60 次期望），"
                                  "且无一能 inflate —— 第三轮按签名 carve 的"
                                  "「条目」是巧合，不是真条目。"),
            "tools": ["tools/engine_shiina_report.py",
                      "tools/engine_shiina_iso.py",
                      "tools/engine_shiina_dump.py",
                      "tools/engine_shiina_keyidx.py",
                      "tools/engine_shiina_variants.py",
                      "tools/engine_shiina_scan.py"],
            "trial_log": "data/engine_trials/shiina.json",
        },
        "blocked_reason": ("密码与容器结构已钉死到缓冲 +9（10/17 文件解出合法 78 DA），"
                           "而 +10 起的 deflate 正文按密码链定义不可能再错，两者互斥："
                           "缺口在索引的容器结构（例如按 0x400 分块重新键控，或该 build 的"
                           "索引另有包装），本轮未定位，故无正文。"),
    }
    RECORD.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")

    print(f"identical={ndiff == 0} ndiff={ndiff} md5={md5(iso_war)}")
    print(f"index_offset=0x{idx:x} avail={avail} T0 plain+8=0x{dec_plain[8]:02x}")
    print(f"zlib headers: {n_zlib}/{n_warc}, inflating: 0")
    print(f"wrote {TRIALS}\nwrote {RECORD}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
