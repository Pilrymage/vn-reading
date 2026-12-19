import sys, re, collections
sys.path.insert(0, r"d:\github\vn-reading\tools")
from build_maggot_probe import PAC, read_index, read_entry, CommandList, Ystb, ystl_paths
info, entries = read_index(PAC / "bn.ypf")
blob = info["blob"]
by = {e.name: e for e in entries}
cmds = CommandList(read_entry(blob, by["ysbin\\ysc.ybn"]))
cnt = collections.Counter(); ex = {}
tgt = sys.argv[1] if len(sys.argv) > 1 else None
for e in entries:
    if not re.fullmatch(r"ysbin\\yst\d+\.ybn", e.name, re.I):
        continue
    try:
        s = Ystb(read_entry(blob, e))
    except ValueError:
        continue
    for op, n, g in s.commands():
        nm = cmds.names.get(op, str(op))
        cnt[nm] += 1
        if tgt and nm == tgt and e.name.endswith("yst00002.ybn") or (tgt and nm == tgt and len(ex.get(nm, [])) < 8):
            strs = [(s.attr_text(d) or "")[:50] for d in g]
            ex.setdefault(nm, []).append((e.name, strs))
print(cnt.most_common(60))
for k, v in ex.items():
    for x in v[:12]:
        print(k, x)
