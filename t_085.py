import re, struct, pathlib
p = pathlib.Path(r"F:\Galgame\_extract\085-Ef A Fairy Tale of the Two\天使的日曜日(精简版)（高质量）\scr_sc.paz")
b = p.read_bytes()
sk = b[0x23]
toc = bytes(x ^ sk for x in b[0x24:0x24+0x2C8])
print("xor-only TOC head:", toc[:64].hex())
print("printable:", re.sub(rb'[^ -~\t]', b'.', toc[:200]))
print()
# entropy / repetition check
import collections
print("unique bytes:", len(set(toc)))
# scan the whole file for plaintext .sc-like content
txt = re.sub(rb'[^ -~\r\n\t]', b'.', b[:200000])
runs = re.findall(rb'[ -~\t]{12,}', b)
print("ascii runs in file:", len(runs))
for r in runs[:15]: print("   ", r[:90])
