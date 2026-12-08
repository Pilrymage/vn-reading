# -*- coding: utf-8 -*-
"""ShiinaRio WARC 1.7 (Future-h / Ayakasi.exe) index decryptor.

Recovered from Ayakasi.exe (self-encrypted .text, unpacked by tools/disasm_aya_unpack.py):

  open_war()  @0x43fe70 : ReadFile 12 bytes, memcmp(buf,"WARC 1",6), buf[6]=='.',
                          version = ((buf[5] + buf[7]*5*2)*5*2) - 0x14a0   -> 170
  decrypt()   @0x440de0 : the CryptKey cipher, exactly as GARbro WarcEncryption.cs
  CryptKey    @0x478a34 : 64-byte ASCII+ShiftJIS banner string, length = strlen()
                          "Crypt Type Yoshikun - Copyright(C) 2000 Y.Yamada/STUDIO "
  HelperKey   @0x478a78 : 20 bytes (SJIS), DES-ish key for DecryptHelper4
  ShiinaImage @0x478eac : reversed byte array (indexed as table[0x478eac - i])
  MaxIndexLen           : hardcoded 0xA0000 = (16 + 0x18) * 16384  -> EntryNameSize=16
"""
import math
import struct
import sys
import zlib

VA_CRYPTKEY = 0x478a34
CRYPTKEY = (b'Crypt Type Yoshikun - Copyright(C) 2000 Y.Yamada/STUDIO '
            b'\x82\xe6\x82\xb5\x82\xad\x82\xf1')
assert len(CRYPTKEY) == 64, len(CRYPTKEY)
HELPERKEY_VA = 0x478a78
SHIINAIMAGE_END_VA = 0x478eac
ENTRY_NAME_SIZE = 0x10
MAX_INDEX_LENGTH = 0xA0000


def sbyte(v):
    v &= 0xFF
    return v - 256 if v >= 128 else v


class ShiinaRioDecoder:
    def __init__(self, version=170, cryptkey=CRYPTKEY, shiina=None, helperkey=None):
        self.version = version
        self.key = cryptkey
        self.shiina = shiina
        self.helperkey = helperkey
        self.rand = 0

    def next_rand(self):
        self.rand = (1566083941 * self.rand + 1) & 0xFFFFFFFF
        return self.rand

    # --- DecryptHelper1: (double) -> double, some series expansion for sin/cos ---
    def helper1(self, a):
        if a < 0:
            return -self.helper1(-a)
        if a < 18.0:
            v0 = a
            v1 = a
            v2 = -(a * a)
            j = 3
            while j < 1000:
                v1 *= v2 / (j * (j - 1))
                v0 += v1 / j
                if v0 == v2:
                    break
                j += 2
            return v0
        flags = 0
        v0_l = 0.0
        v1 = 0.0
        div = 1 / a
        v1_h = 2.0
        v0_h = 2.0
        v1_l = 0.0
        v0 = 0.0
        i = 0
        while True:
            v0 += div
            i += 1
            div *= i / a
            if v0 < v0_h:
                v0_h = v0
            else:
                flags |= 1
            v1 += div
            i += 1
            div *= i / a
            if v1 < v1_h:
                v1_h = v1
            else:
                flags |= 2
            v0 -= div
            i += 1
            div *= i / a
            if v0 > v0_l:
                v0_l = v0
            else:
                flags |= 4
            v1 -= div
            i += 1
            div *= i / a
            if v1 > v1_l:
                v1_l = v1
            else:
                flags |= 8
            if flags == 0xF:
                break
        return ((math.pi - math.cos(a) * (v0_l + v0_h)) - (math.sin(a) * (v1_l + v1_h))) / 2.0

    # --- DecryptHelper2 ---
    def helper2(self, a):
        v3 = 0.0
        if a > 1.0:
            v0 = math.sqrt(a * 2 - 1)
            while True:
                v1 = 1 - self.next_rand() / 4294967296.0
                v2 = 2.0 * self.next_rand() / 4294967296.0 - 1.0
                if v1 * v1 + v2 * v2 > 1.0:
                    continue
                v2 /= v1
                v3 = v2 * v0 + a - 1.0
                if v3 <= 0:
                    continue
                v1 = (a - 1.0) * math.log(v3 / (a - 1.0)) - v2 * v0
                if v1 < -50.0:
                    continue
                if (self.next_rand() / 4294967296.0) <= (math.exp(v1) * (v2 * v2 + 1.0)):
                    break
        else:
            v0 = math.e / (a + math.e)
            while True:
                v1 = self.next_rand() / 4294967296.0
                v2 = self.next_rand() / 4294967296.0
                if v1 < v0:
                    v3 = math.pow(v2, 1.0 / a) if a else 0.0
                    v1 = math.exp(-v3)
                else:
                    v3 = 1.0 - math.log(v2) if v2 else 0.0
                    v1 = math.pow(v3, a - 1.0)
                if (self.next_rand() / 4294967296.0) < v1:
                    break
        return int(v3 * 256.0) & 0xFFFFFFFF

    # --- DoEncryption / Decrypt ---
    def decrypt(self, data, index, length, is_index=False):
        if length < 3 or self.version < 120:
            return
        eff = min(length, 1024)
        self.rand = length & 0xFFFFFFFF
        if self.version > 120:
            a = sbyte(data[index]) ^ sbyte(length)
            b = sbyte(data[index + 1]) ^ sbyte(length // 2)
            fac = 0
            if not is_index and length != MAX_INDEX_LENGTH and self.version > 130:
                if self.shiina:
                    idx = int(self.next_rand() * (len(self.shiina) / 4294967296.0))
                    fac = (self.rand + self.shiina[len(self.shiina) - 1 - idx]) & 0xFFFFFFFF
        else:
            a = data[index]
            b = data[index + 1]
        self.rand ^= int(self.helper1(a) * 100000000.0) & 0xFFFFFFFF
        token = 0.0
        if (a | b) & 0xFFFFFFFF or a or b:
            denom = a * a + b * b
            token = math.acos(a / math.sqrt(denom)) if denom else 0.0
            token = token / math.pi * 180.0
        if b < 0:
            token = 360.0 - token
        x = (fac + (self.helper2(token) & 0xFF)) % len(self.key)
        self._decrypt_content(x, data, index, eff)

    def _decrypt_content(self, x, data, index, length):
        n = 0
        kl = len(self.key)
        for i in range(2, length):
            d = data[index + i]
            if self.version > 120:
                d ^= (self.next_rand() >> 24) & 0xFF
            d = ((d >> 1) | ((d & 1) << 7)) & 0xFF      # RotByteR(d,1)
            d ^= self.key[n] ^ self.key[x]
            data[index + i] = d
            x = d % kl
            n += 1
            if n >= kl:
                n = 0

    def xor_index(self, index_offset, buf):
        n = len(buf) // 4
        for i in range(n):
            v = struct.unpack_from('<I', buf, 4 * i)[0] ^ index_offset
            struct.pack_into('<I', buf, 4 * i, v)
        if self.version >= 170:
            k = (~self.version) & 0xFF
            for i in range(len(buf)):
                buf[i] ^= k

    def decrypt_index(self, index_offset, buf):
        self.decrypt(buf, 0, len(buf), is_index=True)
        self.xor_index(index_offset, buf)


def try_war(path):
    d = open(path, 'rb').read()
    assert d[:6] == b'WARC 1', d[:8]
    ver = 100 + (d[7] - 0x30) * 10
    index_offset = 0xF182AD82 ^ struct.unpack_from('<I', d, 8)[0]
    avail = len(d) - index_offset
    buf = bytearray(MAX_INDEX_LENGTH)
    n = min(avail, MAX_INDEX_LENGTH)
    buf[:n] = d[index_offset:index_offset + n]
    dec = ShiinaRioDecoder(ver)
    dec.decrypt_index(index_offset, buf)
    ok78 = buf[8] == 0x78
    print(f'{path.split(chr(92))[-1]:14s} ver={ver} idx=0x{index_offset:x} avail={avail} '
          f'buf[8]=0x{buf[8]:02x} zlibhead={ok78}')
    if not ok78:
        return None
    z = bytes(buf[8:8 + min(n, MAX_INDEX_LENGTH) - 8])
    try:
        out = zlib.decompressobj().decompress(z)
    except Exception as e:
        print('   inflate failed:', e)
        return None
    print(f'   inflate ok: {len(out)} bytes, entries={len(out)//40}')
    entries = []
    for i in range(0, len(out) - 39, 40):
        raw = out[i:i + 40]
        if raw[0] == 0:
            break
        name = raw[:16].split(b'\0')[0]
        off, size, usize = struct.unpack_from('<III', raw, 16)
        ft, flags = struct.unpack_from('<qI', raw, 28)
        entries.append((name, off, size, usize, ft, flags))
    for e in entries[:12]:
        try:
            nm = e[0].decode('cp932')
        except Exception:
            nm = repr(e[0])
        print(f'     {nm:24s} off={e[1]:#010x} size={e[2]:#x} usize={e[3]:#x} flags={e[5]:#010x}')
    print(f'   total entries: {len(entries)}')
    return dec, out


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    base = r'F:\Galgame\_extract\061-Ayakashibito\Future-h\\'
    for f in ['AYAL_T0.WAR', 'AYAL_T1.WAR', 'AYAL_S0.WAR']:
        try_war(base + f)
