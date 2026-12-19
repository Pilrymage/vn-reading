import sys, collections, re
sys.path.insert(0, 'tools')
from engine_paz import PazArchive, load_keys
from extract_paz import decode_script
t = load_keys()
path, title, pref, name = sys.argv[1:5]
arc = PazArchive(path, t[title][pref])
for e in arc.entries:
    if e.name.lower().startswith(name.lower()):
        blob = arc.read(e)
        txt, codec = decode_script(blob)
        print(e.name, codec, len(txt))
        lines = txt.splitlines()
        n = int(sys.argv[5]) if len(sys.argv) > 5 else 120
        print('\n'.join(lines[:n]))
        break
