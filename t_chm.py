import re, pathlib
p = pathlib.Path(r"F:\Galgame\_extract\085-Ef A Fairy Tale of the Two\天使的日曜日(精简版)（高质量）\ef_fd.chm")
b = p.read_bytes()
print("chm size", len(b), "magic", b[:4])
# CHM has an ITSS/ITSF header; strip to strings
s = [m.group().decode('latin-1') for m in re.finditer(rb'[ -~]{8,}', b)]
print("n strings", len(s))
for x in s[:40]: print("  ", x[:100])
print("... searching for han/kana text in .hhc/.hhk content:")
try:
    body = b.decode('cp932', 'replace')
    jp = re.findall(r'[\u3040-\u30ff\u4e00-\u9fff]{6,}', body)
    print("jp runs:", len(jp), jp[:15])
except Exception as e:
    print(e)
