import pathlib
d = pathlib.Path(r"F:\Galgame\_extract\085-Ef A Fairy Tale of the Two\天使的日曜日(精简版)（高质量）")
known = bytes.fromhex("07966bb6f5451029348f07900c537d8ffb3977e6be8525d2b9d972b554a76e38")
for f in ("ef_fd_cn.exe","effd_sc.dll","ucidec.dll","ucadec.dll"):
    b = (d/f).read_bytes()
    print(f, len(b), "eden-scr-key present:", known in b)
