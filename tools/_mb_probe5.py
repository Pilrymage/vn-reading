import sys, re, collections
sys.path.insert(0, r"d:\github\vn-reading\tools")
from build_maggot_probe import PAC, read_index, read_entry, CommandList, Ystb, ystl_paths
info, entries = read_index(PAC / "bn.ypf")
blob = info["blob"]
by = {e.name: e for e in entries}
cmds = CommandList(read_entry(blob, by["ysbin\\ysc.ybn"]))
titles = ystl_paths(read_entry(blob, by["ysbin\\yst_list.ybn"]))
def nm_of(p): return Path(p.replace("\\","/")).stem
from pathlib import Path
for stem, p in sorted(titles.items()):
    e = by.get("ysbin\\%s.ybn" % stem)
    if not e: continue
    s = Ystb(read_entry(blob, e))
    L=[]
    for op, n, g in s.commands():
        nm = cmds.names.get(op, str(op))
        a=[(s.attr_text(d) or "")[:40] for d in g]
        if nm=="GOSUB" and a and a[0].startswith(("ES.SEL","es.CM.GO")) or nm in("GO","MENU","LOAD") and "userscript" in p:
            L.append((nm,a[:4]))
    if any(x[1] and x[1][0].startswith("ES.SEL") for x in L):
        print(stem, nm_of(p), L)
