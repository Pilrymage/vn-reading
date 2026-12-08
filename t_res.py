import json, re
for root in ("086-Eden","088-Trinoline"):
    d = json.load(open(f"data/nitro_records/{root}.json", encoding="utf-8"))
    recs = d["records"]
    bad = [r["text"] for r in recs if r["kind"] in ("speech","narration","choice","text")]
    pat = re.compile(r"\\[a-zA-Z]|\.message|\.select|^@|^#|\{[^}]*\}|<k>")
    res = [t for t in bad if pat.search(t)]
    print(f"{root}: {len(bad)} text recs, residue={len(res)} {res[:3]}")
    print("   speakers:", sorted({r['speaker'] for r in recs if r['speaker']}))
    print("   parts:", len([r for r in recs if r['kind']=='part']))
