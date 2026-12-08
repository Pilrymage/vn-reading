import json, random
d = json.load(open("data/nitro_records/086-Eden.json", encoding="utf-8"))
texts = [r["text"] for r in d["records"] if r["kind"] in ("speech","narration")]
random.seed(2026)
for i, t in enumerate(random.sample(texts, 10), 1):
    print(f"{i:2d}. {t}")
d2 = json.load(open("data/nitro_records/088-Trinoline.json", encoding="utf-8"))
c = [r["text"] for r in d2["records"] if r["kind"] == "choice"]
print("\nTrinoline choices:", c)
