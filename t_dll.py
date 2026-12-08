import re, struct
p = r"F:\Galgame\_extract\085-Ef A Fairy Tale of the Two\天使的日曜日(精简版)（高质量）\scr_sc.paz"
b = open(p,'rb').read(32)
print("tag cp932:", b.split(b'\0')[0].decode('cp932','replace'))
d = r"F:\Galgame\_extract\085-Ef A Fairy Tale of the Two\天使的日曜日(精简版)（高质量）"
for f in ("effd_sc.dll","ef_fd_cn.exe","ucidec.dll"):
    data = open(d + "\\" + f, 'rb').read()
    s = [m.group().decode('latin-1') for m in re.finditer(rb'[ -~]{6,}', data)]
    print(f"\n--- {f} ({len(data)} B) ---")
    for x in s[:60]:
        print("  ", x)
