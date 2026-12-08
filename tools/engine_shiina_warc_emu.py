# -*- coding: utf-8 -*-
"""Decrypt ShiinaRio WARC 1.7 indexes by emulating Ayakasi.exe's own Decrypt()."""
import struct
import sys
import zlib

sys.path.insert(0, r'D:\github\vn-reading\tools')
sys.stdout.reconfigure(encoding='utf-8')
from disasm_aya_emu import Emu, IB, SCRATCH  # noqa: E402

MAXIDX = 0xA0000
EMU_EXE = r'D:\github\vn-reading\data\_aya_dis\Ayakasi.unpacked.exe'
BASE = r'F:\Galgame\_extract\061-Ayakashibito\Future-h\\'

_emu = None


def emu():
    global _emu
    if _emu is None:
        _emu = Emu(EMU_EXE)
    return _emu


def decrypt_index(path):
    e = emu()
    d = open(path, 'rb').read()
    assert d[:6] == b'WARC 1' and d[6] == 0x2e
    idx_off = 0xF182AD82 ^ struct.unpack_from('<I', d, 8)[0]
    avail = min(len(d) - idx_off, MAXIDX)
    buf = bytearray(MAXIDX)
    buf[:avail] = d[idx_off:idx_off + avail]
    e.wr(SCRATCH, buf)
    e.call(0x440de0, SCRATCH, MAXIDX)
    out = bytearray(e.rd(SCRATCH, MAXIDX))
    # XorIndex: dword ^= index_offset over the whole buffer
    for i in range(0, MAXIDX, 4):
        struct.pack_into('<I', out, i, struct.unpack_from('<I', out, i)[0] ^ idx_off)
    # +8: bytes ^ 0x55 (~version), then zlib
    sk = (~(170) & 0xFF)
    z = bytes(b ^ sk for b in out[8:8 + avail - 8])
    return d, idx_off, avail, out, z


def list_entries(path):
    d, idx_off, avail, out, z = decrypt_index(path)
    name = path.split('\\')[-1]
    print(f'{name:14s} idx=0x{idx_off:08x} avail={avail:7d} buf[8]=0x{out[8]:02x} '
          f'{"" if out[8] == 0x78 else "<-- NOT ZLIB"}')
    if out[8] != 0x78:
        return None
    try:
        raw = zlib.decompressobj().decompress(z)
    except Exception as ex:                        # noqa: BLE001
        print('   inflate failed:', ex)
        return None
    ents = []
    for i in range(0, len(raw) - 39, 40):
        r = raw[i:i + 40]
        nm = r[:16].split(b'\0')[0]
        if not nm:
            continue
        off, size, usize = struct.unpack_from('<III', r, 16)
        ft, flags = struct.unpack_from('<qI', r, 28)
        ents.append(dict(name=nm, off=off, size=size, usize=usize, ft=ft, flags=flags))
    print(f'   inflated {len(raw)} bytes -> {len(ents)} entries')
    for x in ents[:14]:
        try:
            nm = x['name'].decode('cp932')
        except Exception:                          # noqa: BLE001
            nm = repr(x['name'])
        print(f'     {nm:20s} off={x["off"]:>10d} size={x["size"]:>9d} '
              f'unpacked={x["usize"]:>9d} flags={x["flags"]:#010x}')
    return ents


if __name__ == '__main__':
    for f in ['AYAL_T0.WAR', 'AYAL_T1.WAR', 'AYAL_S0.WAR']:
        try:
            list_entries(BASE + f)
        except Exception as ex:                    # noqa: BLE001
            print(f, 'ERR', ex)

