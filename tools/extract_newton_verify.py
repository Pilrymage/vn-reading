import json, random, collections, re
p = r"D:\github\vn-reading\data\nitro_records\103-Newton And the Apple Tree.json"
d = json.load(open(p, encoding="utf-8"))
print("root:", d["root"], "| file:", d["file"], "| codec:", d["codec"], "| tag:", d["tag"])
print("stats:", d["stats"])
recs = d["records"]
kinds = collections.Counter(r["kind"] for r in recs)
print("kinds:", dict(kinds))
txt = [r["text"] for r in recs if r["kind"] in ("speech", "narration", "text")]
random.seed(11)
print("\n--- 10 random body paragraphs")
for s in random.sample(txt, 10):
    print("   ", s[:80])
body = "".join(txt)
cjk = len(re.findall(r"[\u4e00-\u9fff]", body))
kana = len(re.findall(r"[\u3040-\u30ff]", body))
bad = body.count("\ufffd")
print(f"\nchars={len(body)} han={cjk} ({cjk/len(body):.1%}) kana={kana} ({kana/len(body):.3%}) fffd={bad}")
print("latin-ext runs:", len(re.findall(r"[\u00c0-\u024f]{2,}", body)))
print("ctrl chars left:", len(re.findall(r"[\x00-\x08\x0b-\x1f]", body)))
spk = collections.Counter(r.get("speaker","") for r in recs if r["kind"]=="speech")
print("top speakers:", spk.most_common(10))
print("speech/narration:", kinds.get("speech"), kinds.get("narration"))
