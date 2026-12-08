from engine_paz import PazArchive, load_keys
tables = load_keys()
def dump(path, title, keyname, out):
    a = PazArchive(path, tables[title][keyname])
    print(f"== {path.split(chr(92))[-1]} n={len(a)}")
    for e in a.entries:
        print(f"   {e.name:10s} {e.original_length:>8d} comp={e.compressed}")
    data = a.read(a.entries[0])
    print("--- first entry decoded (first 1200 B) ---")
    print(data[:1200].decode('gbk','replace'))
    return a
a = dump(r"F:\Galgame\_extract\086-Eden\eden\scr_cn.paz", "eden* (jp)", "pmscr", None)
