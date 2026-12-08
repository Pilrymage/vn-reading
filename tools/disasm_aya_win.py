# -*- coding: utf-8 -*-
"""Extract a window of the objdump text by address range."""
import re
import sys

sys.stdout.reconfigure(encoding='utf-8')
DIS = r'D:\github\vn-reading\data\_aya_dis\unpacked.dis'
lines = open(DIS, encoding='utf-8', errors='replace').read().splitlines()
pat = re.compile(r'^\s*([0-9a-f]+):\t')


def around(lo, hi):
    out = []
    for ln in lines:
        m = pat.match(ln)
        if m:
            a = int(m.group(1), 16)
            if lo <= a < hi:
                out.append(ln)
    return out


if __name__ == '__main__':
    lo = int(sys.argv[1], 16)
    hi = int(sys.argv[2], 16)
    for ln in around(lo, hi):
        print(ln)
