# -*- coding: utf-8 -*-
"""Validate the full entry chain: WARC Decrypt(data+8, size-8) -> KMKM xor -> zlib."""
import struct
import sys
import zlib

sys.path.insert(0, r'D:\github\vn-reading\tools')
sys.stdout.reconfigure(encoding='utf-8')
from disasm_aya_emu import Emu, SCRATCH  # noqa: E402

BASE = r'F:\Galgame\_extract\061-Ayakashibito\Future-h\\'
E = Emu(r'D:\github\vn-reading\data\_aya_dis\Ayakasi.unpacked.exe')
E.wr(0x30000000 + 0x8000, b'\xb8\x40\x00\x00\x00\xc2\x04\x00')
E.uc.mem_write(0x46520c, struct.pack('<I', 0x30000000 + 0x8000))


def try_entry(path, off, size):
    d = open(path, 'rb').read()
    sig_enc, usize = struct.unpack_from('<II', d, off)
    body = bytearray(d[off + 8:off + size])          # payload, size-8 bytes
    E.wr(SCRATCH, bytes(body))
    E.call(0x440de0, SCRATCH, len(body))
    body = bytearray(E.rd(SCRATCH, len(body)))
    key = 0xB4B2B4B2
    n = len(body) // 4
    for i in range(2, n):
        struct.pack_into('<I', body, 4 * i, struct.unpack_from('<I', body, 4 * i)[0] ^ key)
    for i in range(n * 4, len(body)):
        body[i] ^= 0xB2
    try:
        dec = zlib.decompressobj()
        out = dec.decompress(bytes(body))
        return out, len(dec.unused_data)
    except Exception as ex:                          # noqa: BLE001
        return None, str(ex)


if __name__ == '__main__':
    tests = [('AYAL_T1.WAR', 12, 24927), ('AYAL_T1.WAR', 24939, 1168),
             ('AYAL_T0.WAR', 12, 4850), ('AYAL_D0.WAR', 12, 19658)]
    for f, off, size in tests:
        d = open(BASE + f, 'rb').read()
        sig_enc, usize = struct.unpack_from('<II', d, off)
        sig = (sig_enc ^ ((usize ^ 0x82AD82) & 0xFFFFFF)) & 0xFFFFFF
        tag = struct.pack('<I', sig)[:3]
        ok = False
        for delta in (0, -1, 1, -2, 2, -8, 8, -16, 16):
            out, info = try_entry(BASE + f, off, size + delta)
            if out is not None:
                print(f'{f} off={off} size={size+delta} {tag!r} usize={usize} -> OK {len(out)} bytes')
                print('   head:', out[:48])
                try:
                    print('   sjis:', out[:48].decode('cp932', 'replace'))
                except Exception:                    # noqa: BLE001
                    pass
                ok = True
                break
        if not ok:
            print(f'{f} off={off} size={size} {tag!r} usize={usize} -> {out is not None} {info[:60]}')
