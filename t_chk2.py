import json, random
d = json.load(open(r"data\nitro_records\086-Eden.json", encoding="utf-8"))
recs = d["records"]
random.seed(11)
print("stats:", d["stats"])
for r in random.sample([x for x in recs if x["text"]], 10):
    print(f"  [{r['kind']}/{r['speaker']}] {r['text'][:100]}")
print("--- parts ---")
print([r["text"] for r in recs if r["kind"]=="part"][:12])
bad = [r["text"] for r in recs if "\ufffd" in r["text"]]
print("fffd count", len(bad))
