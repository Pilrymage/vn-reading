# -*- coding: utf-8 -*-
import struct, sys, os

def avg32_lz(input_bytes, out_len):
    """Port of GARbro SeenOpener.LzDecompress (AVG32 PACK)."""
    out = bytearray()
    p = 0
    mask = 0
    bits = 0
    while len(out) < out_len:
        mask >>= 1
        if mask == 0:
            bits = input_bytes[p]; p += 1
            mask = 0x80
        if bits & mask:
            out.append(input_bytes[p]); p += 1
        else:
            off = input_bytes[p] | (input_bytes[p+1] << 8); p += 2
            cnt = (off & 0xF) + 2
            off >>= 4
            start = len(out) - off - 1
            for i in range(cnt):
                out.append(out[start + i])
    return bytes(out)


def parse_pacl(data):
    """'PACL' archive of AVG32 SEEИ scripts."""
    count = struct.unpack_from("<I", data, 0x10)[0]
    entries = []
    off = 0x20
    for i in range(count):
        name = data[off:off+0x10].split(b"\0")[0].decode("cp932", "replace")
        eoff, size, usize, packed = struct.unpack_from("<IIII", data, off + 0x10)
        entries.append((name, eoff, size, usize, packed))
        off += 0x20
    return entries


if __name__ == "__main__":
    p = r"F:\Galgame\_extract\083-Kanon\KANON（汉化）\DAT\SEEN.TXT"
    data = open(p, "rb").read()
    print("magic", data[:4], "count", struct.unpack_from("<I", data, 0x10)[0])
    es = parse_pacl(data)
    print(len(es), es[:3])
    for name, eoff, size, usize, packed in es[:6]:
        blk = data[eoff:eoff+size]
        print("==", name, eoff, size, usize, packed, blk[:8])
        if blk[:4] == b"PACK":
            out = avg32_lz(blk[0x10:], usize)
            print("   unpacked", len(out), out[:60])
        else:
            print("   raw", blk[:120])
