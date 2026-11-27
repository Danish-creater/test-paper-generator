import re, xlrd, openpyxl
def rows_of(path):
    if path.endswith('.xlsx'):
        wb = openpyxl.load_workbook(path, data_only=True)
        for ws in wb.worksheets:
            for r in ws.iter_rows(values_only=True):
                yield [c for c in r]
    else:
        wb = xlrd.open_workbook(path)
        for s in wb.sheets():
            for i in range(s.nrows):
                yield s.row_values(i)
def parse_descriptor(path):
    """Return title, list of dict(qno, key, topic, subtopic, descriptor, marks, section)."""
    title, header, section, out = None, None, None, []
    for row in rows_of(path):
        cells = ['' if c is None else (str(c).strip() if not isinstance(c, float) else c) for c in row]
        vals = [c for c in cells if c != '']
        if not vals: continue
        if header is None:
            low = [str(c).lower() for c in cells]
            if any('q' in x and 'no' in x for x in low) or any(x.startswith('q.') for x in low):
                header = low; continue
            if title is None: title = str(vals[0])
            continue
        if len(vals) <= 2 and not isinstance(vals[0], float) and not re.match(r'^\d+(\.\d+)?$', str(vals[0])):
            section = ' / '.join(str(v) for v in vals); continue
        qc = cells[0]
        try: qno = int(float(qc))
        except (ValueError, TypeError):
            m = re.match(r'^(\d+)', str(qc));
            if not m: continue
            qno = int(m.group(1))
        rec = {'qno': qno, 'section': section, 'raw': cells}
        for i, h in enumerate(header):
            if i >= len(cells) or cells[i] == '': continue
            v = cells[i]
            if 'option' in h or h in ('ans', 'answer', 'key', 'ans.'): rec['key'] = str(v).strip()
            elif 'sub' in h and 'topic' in h: rec['subtopic'] = str(v)
            elif 'topic' in h or 'chapter' in h or 'lesson' in h: rec['topic'] = str(v)
            elif 'descrip' in h or 'skill' in h or 'objective' in h: rec['descriptor'] = str(v)
            elif h in ('mm', 'marks', 'mark', 'max marks', 'm.m.') or 'mark' in h: 
                try: rec['marks'] = float(v)
                except ValueError: pass
        out.append(rec)
    return title, header, out
if __name__ == '__main__':
    import json, sys
    m = json.load(open('manifest.json'))
    for r in m:
        if 'des' not in r: continue
        try:
            t, h, qs = parse_descriptor(r['des'])
            keys = sum(1 for q in qs if q.get('key'))
            print(f"{r['subject']:9} C{r['cls']} {r['variant']:4} q={len(qs):3} mcqkeys={keys:3} marks={sum(q.get('marks',0) for q in qs):5} hdr={h}")
        except Exception as e:
            print('ERR', r['des'], e)
