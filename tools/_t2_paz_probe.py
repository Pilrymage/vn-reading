import sys, collections, time
sys.path.insert(0, 'tools')
from engine_paz import PazArchive, load_keys
t = load_keys()
path, title, pref = sys.argv[1], sys.argv[2], sys.argv[3]
t0 = time.time()
arc = PazArchive(path, t[title][pref])
ents = list(arc.entries) if hasattr(arc, 'entries') else None
print(len(arc), time.time() - t0)
print([a for a in dir(arc) if not a.startswith('_')])
if ents:
    print(ents[0])
    c = collections.Counter(e.name.rsplit('.', 1)[-1] for e in ents)
    print(c)
    import re
    pre = collections.Counter(re.match(r'[a-z]*', e.name).group(0) for e in ents)
    print(pre.most_common(40))
    print([e.name for e in ents[:30]])
    e = ents[0]
    d = arc.read(e)
    print(e.name, len(d), d[:16])
