"""Fail deployment if shipped classic chapter records diverge from the live GX release."""
import json
import sys
from pathlib import Path

public=json.loads(Path(__file__).with_name('classics.json').read_text())['entries']
seed=json.loads(Path(sys.argv[1]).read_text())
sources={s['source_id']:s for s in seed['sources']}
edges={e['passage_id'] for e in seed['rule_passages'] if e['support_kind']=='method_basis'}
entries=[]
for p in seed['passages']:
    s=sources[p['source_id']]
    if s['source_kind'].startswith('classical_') and p['passage_id'] in edges and p.get('section') and p.get('support_scope'):
        entries.append({'id':p['passage_id'],'book':s['title'],'chapter':p['section'],'scope':p['support_scope']})
if entries!=public:raise SystemExit('Public classic chapters differ from live release')
print(f'Verified {len(entries)} classic chapter records against the private GX release.')
