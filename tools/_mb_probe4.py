import sys, re, collections
sys.path.insert(0, r"d:\github\vn-reading\tools")
from build_maggot_probe import PAC, read_index, read_entry, CommandList, Ystb, ystl_paths
info, entries = read_index(PAC / "bn.ypf")
blob = info["blob"]
by = {e.name: e for e in entries}
cmds = CommandList(read_entry(blob, by["ysbin\\ysc.ybn"]))
titles = ystl_paths(read_entry(blob, by["ysbin\\yst_list.ybn"]))
cnt = collections.Counter(); ex={}
for stem, p in titles.items():
    if "userscript" not in p: continue
    e = by.get("ysbin\\%s.ybn" % stem)
    if not e: continue
    s = Ystb(read_entry(blob, e))
    for op, n, g in s.commands():
        nm = cmds.names.get(op, str(op))
        if nm=="GOSUB" and g:
            k=(s.attr_text(g[0]) or "")
            cnt[k]+=1
            ex.setdefault(k,[(s.attr_text(d) or "")[:30] for d in g[1:4]])
        elif nm in("GO","LOAD","END","MENU"):
            cnt[nm]+=1; ex.setdefault(nm,[(s.attr_text(d) or "")[:60] for d in g[:4]])
for k,v in cnt.most_common(70): print(v,k,ex[k])
