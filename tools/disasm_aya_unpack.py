# -*- coding: utf-8 -*-
"""Ayakasi.exe self-decryptor replicator.

Entry stub in .riox (VA 0x497000):
    mov esi,0x401000 ; mov ecx,0x638e0 ; mov ebx,0x0BA84018 ; mov eax,-1 ; edx=0
loop:
    mov edi,eax            (before shr)
    lea ebx,[ebx+ebx*4+0x3711]   ; ebx = ebx*5 + 0x3711
    mov dl,[esi]
    shr eax,8
    xor dl,bl              -> plaintext byte
    and edi,0xFF
    mov [esi],dl
    xor edi,edx
    inc esi
    xor eax,[edi*4+0x873060]
    dec ecx ; jnz loop

=> plaintext[i] = ciphertext[i] ^ low_byte(LCG^i(0x0BA84018))
The table at 0x873060 only feeds the trailing checksum, not the plaintext.
"""
import struct
import sys

sys.stdout.reconfigure(encoding='utf-8')
PATH = r'F:\Galgame\_extract\061-Ayakashibito\Future-h\Ayakasi.exe'
OUT = r'D:\github\vn-reading\data\_aya_dis\Ayakasi.unpacked.exe'
d = bytearray(open(PATH, 'rb').read())

TEXT_VA, TEXT_LEN = 0x401000, 0x638e0
TEXT_OFF = 0x1000
SEED = 0x0BA84018

ebx = SEED
ks = bytearray(TEXT_LEN)
for i in range(TEXT_LEN):
    ebx = (ebx * 5 + 0x3711) & 0xFFFFFFFF
    ks[i] = ebx & 0xFF

plain = bytes(a ^ b for a, b in zip(d[TEXT_OFF:TEXT_OFF + TEXT_LEN], ks))

print('first 32 plaintext bytes:', plain[:32].hex(' '))
print('first 32 cipher bytes   :', bytes(d[TEXT_OFF:TEXT_OFF+32]).hex(' '))
print('prologue 55 8b ec count :', plain.count(bytes([0x55, 0x8b, 0xec])))
print('ret c3 count            :', plain.count(b'\xc3'))
print('int3 cc count           :', plain.count(b'\xcc'))
# frequent byte pairs sanity
print('first disasm-ish text   :', plain[:48])

d[TEXT_OFF:TEXT_OFF + TEXT_LEN] = plain
open(OUT, 'wb').write(bytes(d))
print('written', OUT)
