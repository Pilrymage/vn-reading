import sys, json, collections
sys.path.insert(0, 'tools')
from story_graph import StoryGraphDB
db = StoryGraphDB()
b = sys.argv[1]
n = int(sys.argv[2]) if len(sys.argv) > 2 else 15
d = db.load_book(b)
print(d.keys())
print('entry', d['entry_node'], 'nodes', len(d['nodes']), 'edges', len(d['edges']))
nodes = d['nodes']
for i, (nid, nd) in enumerate(nodes.items()):
    if i >= n: break
    recs = nd['records']
    k = collections.Counter(r.get('kind') for r in recs)
    print(nid, repr(nd.get('title')), nd.get('node_type'), dict(k))
print('edges sample', d['edges'][:3])
