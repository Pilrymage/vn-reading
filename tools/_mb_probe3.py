import sys, re
sys.path.insert(0, r"d:\github\vn-reading\tools")
from build_maggot_probe import PAC, read_index, read_entry, CommandList, Ystb, ystl_paths
info, entries = read_index(PAC / "bn.ypf")
blob = info["blob"]
by = {e.name: e for e in entries}
cmds = CommandList(read_entry(blob, by["ysbin\\ysc.ybn"]))
titles = ystl_paths(read_entry(blob, by["ysbin\\yst_list.ybn"]))
key = sys.argv[1]
for stem, p in titles.items():
    if key in p:
        print(stem, p)
        e = by["ysbin\\%s.ybn" % stem]
        s = Ystb(read_entry(blob, e))
        for op, n, g in s.commands():
            nm = cmds.names.get(op, str(op))
            if nm in ("LET","IF","IFEND","INT","RETURN","ELSE","IFBLEND","S_INT","LOOP","LOOPEND","RETURNCODE"): continue
            strs = [(s.attr_text(d) or "")[:40].replace("\r\n","/") for d in g]
            print(nm, strs)
        break
