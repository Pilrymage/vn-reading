# -*- coding: utf-8 -*-
"""Hexdump helper around data discovered in Ayakasi.exe + entropy map of .data."""
import sys

sys.stdout.reconfigure(encoding='utf-8')
PATH = r'F:\Galgame\_extract\061-Ayakashibito\Future-h\Ayakasi.exe'
d = open(PATH, 'rb').read()
IB = 0x400000


def va2off(va):
    return va - IB


def hd(va_start, length, base_note=''):
    off = va2off(va_start)
    print(f'--- dump va={va_start:#08x} off={off:#08x} len={length:#x} {base_note}')
    for row in range(0, length, 16):
        o = off + row
        chunk = d[o:o + 16]
        hx = ' '.join(f'{b:02x}' for b in chunk)
        asc = ''.join(chr(b) if 32 <= b < 127 else '.' for b in chunk)
        print(f'  {va_start+row:08x}  {hx:<47s} |{asc}|')


if __name__ == '__main__':
    hd(0x478720, 0x60, 'before WARC 1.7')
    hd(0x478a00, 0x200, 'crypt type + 0xF182AD82 struct')
    hd(0x485100, 0x100, 'second 0xF182AD82')
