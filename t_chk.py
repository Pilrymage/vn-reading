import json, collections
d = json.load(open(r"data\nitro_records\088-Trinoline.json", encoding="utf-8"))
print("stats:", d["stats"])
recs = d["records"]
print("kinds:", collections.Counter(r["kind"] for r in recs))
texts = [r["text"] for r in recs if r["kind"] in ("speech","narration")]
import random; random.seed(7)
for t in random.sample(texts, 12): print("  *", t[:110])
bad = [t for t in texts if "\ufffd" in t or "乫" in t or "劅" in t]
print("mojibake samples:", len(bad), bad[:3])
