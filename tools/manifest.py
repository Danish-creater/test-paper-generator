import os, re, json, sys
ROOT = sys.argv[1]
rows = {}
for dp, _, fs in os.walk(ROOT):
    if 'class12_test_paper_generator' in dp: continue
    for f in fs:
        p = os.path.join(dp, f)
        kind = 'que' if re.search(r'\bQue\b', f) else 'sol' if re.search(r'\bSol\b', f) else 'des' if re.search(r'\bDesc?\b|Descriptor', f) else None
        if not kind: continue
        m = re.search(r'C\s?(\d)', f.split('GMe')[-1] if 'GMe' in f else f.split('NCERT')[-1])
        cls = int(m.group(1)) if m else None
        subj = f.split(' ')[0]
        if f.startswith('Descriptor'): subj = 'Eng'
        if 'Lit' in f: subj = f.split(' ')[0] + ' Lit'
        variant = ' '.join(x for x in ['OS' if ' OS' in f else '', 'CBSE' if 'CBSE' in f else '', 'ICSE' if 'ICSE' in f else ''] if x)
        key = (subj, cls, variant)
        rows.setdefault(key, {})[kind] = p
out = []
for (s, c, v), d in sorted(rows.items(), key=lambda x: (x[0][0], x[0][1] or 0, x[0][2])):
    out.append(dict(subject=s, cls=c, variant=v, **d))
    print(f"{s:10} C{c} {v:5} " + ' '.join(k for k in ('que','sol','des') if k in d))
json.dump(out, open('manifest.json','w'), indent=1)
print(len(out))
