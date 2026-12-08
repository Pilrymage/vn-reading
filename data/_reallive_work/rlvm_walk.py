# -*- coding: utf-8 -*-
"""RealLive bytecode walker (rlvm-compatible), probe version."""
import struct, sys

XOR = [
    0x8b,0xe5,0x5d,0xc3,0xa1,0xe0,0x30,0x44,0x00,0x85,0xc0,0x74,
    0x09,0x5f,0x5e,0x33,0xc0,0x5b,0x8b,0xe5,0x5d,0xc3,0x8b,0x45,
    0x0c,0x85,0xc0,0x75,0x14,0x8b,0x55,0xec,0x83,0xc2,0x20,0x52,
    0x6a,0x00,0xe8,0xf5,0x28,0x01,0x00,0x83,0xc4,0x08,0x89,0x45,
    0x0c,0x8b,0x45,0xe4,0x6a,0x00,0x6a,0x00,0x50,0x53,0xff,0x15,
    0x34,0xb1,0x43,0x00,0x8b,0x45,0x10,0x85,0xc0,0x74,0x05,0x8b,
    0x4d,0xec,0x89,0x08,0x8a,0x45,0xf0,0x84,0xc0,0x75,0x78,0xa1,
    0xe0,0x30,0x44,0x00,0x8b,0x7d,0xe8,0x8b,0x75,0x0c,0x85,0xc0,
    0x75,0x44,0x8b,0x1d,0xd0,0xb0,0x43,0x00,0x85,0xff,0x76,0x37,
    0x81,0xff,0x00,0x00,0x04,0x00,0x6a,0x00,0x76,0x43,0x8b,0x45,
    0xf8,0x8d,0x55,0xfc,0x52,0x68,0x00,0x00,0x04,0x00,0x56,0x50,
    0xff,0x15,0x2c,0xb1,0x43,0x00,0x6a,0x05,0xff,0xd3,0xa1,0xe0,
    0x30,0x44,0x00,0x81,0xef,0x00,0x00,0x04,0x00,0x81,0xc6,0x00,
    0x00,0x04,0x00,0x85,0xc0,0x74,0xc5,0x8b,0x5d,0xf8,0x53,0xe8,
    0xf4,0xfb,0xff,0xff,0x8b,0x45,0x0c,0x83,0xc4,0x04,0x5f,0x5e,
    0x5b,0x8b,0xe5,0x5d,0xc3,0x8b,0x55,0xf8,0x8d,0x4d,0xfc,0x51,
    0x57,0x56,0x52,0xff,0x15,0x2c,0xb1,0x43,0x00,0xeb,0xd8,0x8b,
    0x45,0xe8,0x83,0xc0,0x20,0x50,0x6a,0x00,0xe8,0x47,0x28,0x01,
    0x00,0x8b,0x7d,0xe8,0x89,0x45,0xf4,0x8b,0xf0,0xa1,0xe0,0x30,
    0x44,0x00,0x83,0xc4,0x08,0x85,0xc0,0x75,0x56,0x8b,0x1d,0xd0,
    0xb0,0x43,0x00,0x85,0xff,0x76,0x49,0x81,0xff,0x00,0x00,0x04,
    0x00,0x6a,0x00,0x76,
]

KEYS = {
 'little_busters': [(bytes([0xa8,0x28,0xfd,0x66,0xa0,0x23,0x77,0x69,0xf9,0x45,0xf8,0x2c,0x7c,0x00,0xad,0xf4]), 256, 257)],
 'little_busters_ex': [(bytes([0xa8,0x28,0xfd,0x71,0xb4,0x23,0x64,0x15,0x96,0x48,0x8a,0x43,0x62,0x0e,0xad,0xf0]), 256, 128),
                        (bytes([0xde,0xd9,0x4a,0x18,0xaf,0x23,0x1d,0x9a,0xac,0x23,0x25,0x48,0xd8,0xd4,0x8f,0xa7]), 384, 128),
                        (bytes([0xde,0xf1,0xb7,0x69,0x1b,0x00,0x79,0x8f,0x3a,0x6b,0xaf,0x0b,0xba,0xda,0x22,0x57]), 512, 16),
                        (bytes([0x76,0xf1,0xb7,0x69,0x1b,0x00,0x79,0x8f,0x3a,0x6b,0xaf,0x0b,0xba,0xda,0x22,0x57]), 528, 113)],
}


def decompress(src, srclen, dstlen, key=None):
    dst = bytearray()
    if srclen < 9:
        raise ValueError("too short")
    p, end, mask, bit = 8, srclen, 8, 1
    flag = src[p] ^ XOR[mask & 255]; p += 1; mask += 1
    while p < end and len(dst) < dstlen:
        if bit == 256:
            bit = 1
            flag = src[p] ^ XOR[mask & 255]; p += 1; mask += 1
        if flag & bit:
            dst.append(src[p] ^ XOR[mask & 255]); p += 1; mask += 1
        else:
            c = src[p] ^ XOR[mask & 255]; p += 1; mask += 1
            c += (src[p] ^ XOR[mask & 255]) << 8; p += 1; mask += 1
            rep = len(dst) - ((c >> 4) - 1) - 1
            cnt = (c & 0x0f) + 2
            if rep < 0 or rep >= len(dst):
                raise ValueError("corrupt repeat")
            for _ in range(cnt):
                dst.append(dst[rep]); rep += 1
        bit <<= 1
    if key:
        b = bytearray(dst)
        for k, off, ln in key:
            for i in range(ln):
                if off + i < len(b):
                    b[off + i] ^= k[i % 16]
        dst = b
    return bytes(dst)


def toc(data, n=10000):
    out = {}
    for i in range(n):
        o = i * 8
        if o + 8 > len(data):
            break
        offs, ln = struct.unpack_from("<II", data, o)
        if offs and offs < len(data):
            out[i] = (offs, ln)
    return out


# ---------- expression tokenizers (port of expression.cc) ----------
def is_sjis(b):
    return 0x81 <= b <= 0x9f or 0xe0 <= b <= 0xef


def next_token(d, i):
    if d[i] != 0x24:      # '$'
        return 0
    i += 1
    if d[i] == 0xff:
        return 6
    i += 1
    if d[i] != 0x5b:      # '['
        return 2
    return 4 + next_expression(d, i + 1)


def next_term(d, i):
    if d[i] == 0x28:      # '('
        return 2 + next_expression(d, i + 1)
    if d[i] == 0x5c:      # '\\'
        return 2 + next_term(d, i + 2)
    return next_token(d, i)


def next_arith(d, i):
    lhs = next_term(d, i)
    if d[i + lhs] == 0x5c:
        return lhs + 2 + next_arith(d, i + lhs + 2)
    return lhs


def next_cond(d, i):
    lhs = next_arith(d, i)
    if d[i + lhs] == 0x5c and 0x28 <= d[i + lhs + 1] <= 0x2d:
        return lhs + 2 + next_arith(d, i + lhs + 2)
    return lhs


def next_and(d, i):
    lhs = next_cond(d, i)
    if d[i + lhs] == 0x5c and d[i + lhs + 1] == 0x3c:
        return lhs + 2 + next_and(d, i + lhs + 2)
    return lhs


def next_expression(d, i):
    lhs = next_and(d, i)
    if d[i + lhs] == 0x5c and d[i + lhs + 1] == 0x3d:
        return lhs + 2 + next_expression(d, i + lhs + 2)
    return lhs


def next_string(d, i, n):
    quoted = False
    j = i
    while True:
        if j >= n:
            return j - i
        if quoted:
            quoted = not (d[j] == 0x22 and d[j - 1] != 0x5c)
            if not quoted and d[j - 1] != 0x5c:
                j += 1
                break
        else:
            quoted = d[j] == 0x22 and d[j - 1] != 0x5c
            if d[j:j + 9] == b"###PRINT(":
                j += 9
                j += 1 + next_expression(d, j)
                continue
            b = d[j]
            if not (is_sjis(b) or 0x61 <= b <= 0x7a or 0x41 <= b <= 0x5a or
                    0x30 <= b <= 0x39 or b in (0x20, 0x3f, 0x5f, 0x22, 0x5c)):
                break
        if is_sjis(d[j]):
            j += 2
        else:
            j += 1
    return j - i


def next_data(d, i, n):
    b = d[i]
    if b == 0x2c:
        return 1 + next_data(d, i + 1, n)
    if b == 0x0a:
        return 3 + next_data(d, i + 3, n)
    if is_sjis(b) or 0x41 <= b <= 0x5a or 0x30 <= b <= 0x39 or \
            b in (0x20, 0x3f, 0x5f, 0x22) or d[i:i + 9] == b"###PRINT(":
        return next_string(d, i, n)
    if b in (0x61, 0x28):
        end = i
        first = d[end]; end += 1
        if first == 0x61:
            end += 1
            if d[end] == 0x61:
                end += 2
            if d[end] != 0x28:
                end += next_data(d, end, n)
                return end - i
            end += 1
        while d[end] != 0x29:
            end += next_data(d, end, n)
        end += 1
        if d[end] == 0x5c:
            end += next_expression(d, end)
        return end - i
    return next_expression(d, i)


# ---------- bytecode walk ----------
def walk(d, n):
    """Yield ('text', bytes) / ('cmd', bytes8, params) / ('meta', ...)."""
    i = 0
    out = []
    while i < n:
        c = d[i]
        if c in (0x00, 0x2c):
            i += 1
            continue
        if c == 0x0a:
            i += 3
            continue
        if c in (0x40, 0x21):   # '@' '!'
            i += 3
            continue
        if c == 0x24:           # '$'
            ln = next_expression(d, i)
            i += max(ln, 1)
            continue
        if c == 0x23:           # '#'
            cmd = d[i:i + 8]
            argc = cmd[5] | (cmd[6] << 8)
            modtype = cmd[1]
            module = cmd[2]
            opcode = cmd[3] | (cmd[4] << 8)
            j = i + 8
            # pointer-type commands carry raw ids, others carry (params)
            op = (cmd[1] << 24) | (cmd[2] << 16) | (cmd[4] << 8) | cmd[3]
            if op in (0x00010000, 0x00010005, 0x00050001, 0x00050005,
                      0x00060001, 0x00060005):
                out.append(("cmd", cmd, []))
                i = j + 4
                continue
            if op in (0x00010001, 0x00010002, 0x00010006, 0x00010007,
                      0x00050002, 0x00050006, 0x00050007,
                      0x00060000, 0x00060002, 0x00060006, 0x00060007):
                # goto_if (expr) id
                if j < n and d[j] == 0x28:
                    j += 1 + next_expression(d, j + 1)
                    if j < n and d[j] == 0x29:
                        j += 1
                i = j + 4
                out.append(("cmd", cmd, []))
                continue
            if op in (0x00010003, 0x00010008, 0x00050003, 0x00050008,
                      0x00060003, 0x00060008, 0x00010004, 0x00010009,
                      0x00050004, 0x00050009, 0x00060004, 0x00060009):
                # goto_on / goto_case: repr + {targets}
                if j < n and d[j] == 0x28:
                    j += 1 + next_expression(d, j + 1)
                    if j < n and d[j] == 0x29:
                        j += 1
                elif j < n:
                    j += 1 + next_expression(d, j + 1)
                i = j + argc * 4 + 1
                out.append(("cmd", cmd, []))
                continue
            params = []
            if j < n and d[j] == 0x28:
                j += 1
                while j < n and d[j] != 0x29:
                    ln = next_data(d, j, n)
                    if ln <= 0:
                        ln = 1
                    params.append(d[j:j + ln])
                    j += ln
                j += 1
            i = j
            out.append(("cmd", cmd, params))
            continue
        # TextoutElement
        j = i
        quoted = False
        while j < n:
            if quoted:
                quoted = d[j] != 0x22
                if d[j] == 0x5c and j + 1 < n and d[j + 1] == 0x22:
                    j += 1
            else:
                if d[j] == 0x2c:
                    j += 1
                quoted = d[j] == 0x22
                if d[j] in (0x00, 0x23, 0x24, 0x0a, 0x40, 0x21):
                    break
            if is_sjis(d[j]):
                j += 2
            else:
                j += 1
        if j == i:
            j = i + 1
        out.append(("text", d[i:j], None))
        i = j
    return out


def get_text(repr_bytes):
    """Port of TextoutElement::GetText."""
    out = bytearray()
    quoted = False
    i, n = 0, len(repr_bytes)
    while i < n:
        c = repr_bytes[i]
        if c == 0x22:
            i += 1
            quoted = not quoted
        elif quoted and c == 0x5c:
            i += 1
            if i < n and repr_bytes[i] == 0x22:
                i += 1
                out.append(0x22)
            else:
                out.append(0x5c)
        else:
            if is_sjis(c) and i + 1 < n:
                out += repr_bytes[i:i + 2]
                i += 1
            else:
                out.append(c)
            i += 1
    return bytes(out)
