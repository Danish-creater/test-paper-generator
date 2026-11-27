"""Build data/gme/*.json from the GMe dataset (OCR cache + descriptor sheets)."""
import json, re, glob, hashlib, os, sys
from des import parse_descriptor
SUBJ = {'Maths': 'Mathematics', 'Eng': 'English', 'Eng Lit': 'English Literature', 'Hindi': 'Hindi',
        'Hindi Lit': 'Hindi Literature', 'EVS': 'EVS', 'Com': 'Computer', 'Phy': 'Physics', 'Bio': 'Biology',
        'Geo': 'Geography', 'H&C': 'History & Civics'}
JUNK = re.compile(r'(Space For Rough Work|highlight the strengths|Personal Development Plan|next steps in their|Leading change|GLOBAL|CLASSROOM|Global\s*\S*\s*(PS1|VE)|Always Compete|Page \d+ of|Teacher.s Notes|printed pages|^T\d\s+U[A-Z]|Compete With Yourself|ASSESSMENTS|Assessments for Every|SOLUTION|Answer with details)', re.I)
def ocr_text(pdf):
    h = hashlib.md5(pdf.encode()).hexdigest()[:10]
    d = json.load(open(f'ocr/{h}.json'))
    lines = []
    for p in d['pages']:
        for l in p.splitlines():
            l = l.strip(' ;|')
            if l and not JUNK.search(l): lines.append(l)
    return lines
NUM = re.compile(r'(?:^|(?<=\s))([0-9liI]{1,2})\s*[.)]\s+', re.M)
def _num(tok):
    t = tok.replace('l', '1').replace('i', '1').replace('I', '1')
    return int(t) if t.isdigit() else None
def split_numbered(lines, maxq, start=1):
    """Cut text at question numbers that appear in increasing order (tolerates OCR-dropped numbers)."""
    text = '\n'.join(lines)
    cuts, expect = [], start
    for m in NUM.finditer(text):
        n = _num(m.group(1))
        if n is None or n > maxq: continue
        if expect <= n <= expect + 2:
            cuts.append((n, m.start(), m.end())); expect = n + 1
    out = {}
    for i, (n, s, e) in enumerate(cuts):
        end = cuts[i + 1][1] if i + 1 < len(cuts) else len(text)
        out[n] = text[e:end].strip()
    return out
OPT = re.compile(r'\(([A-Da-d0-9])\)\s*')
def split_options(text):
    parts = OPT.split(text)
    if len(parts) >= 9:   # OCR misreads (B)->(8), (C)/(D)->(0): relabel markers by position
        for j, i in enumerate(range(1, 9, 2)): parts[i] = 'ABCD'[j]
    if len(parts) < 7: return text.strip(), None
    stem, opts = parts[0].strip(), {}
    for i in range(1, len(parts) - 1, 2): opts.setdefault(parts[i], parts[i + 1].strip().split('\n')[0].strip())
    if not all(k in opts for k in 'ABC'): return text.strip(), None
    return stem, [opts.get(k, 'Not sure') for k in 'ABCD']
def parse_sol(text):
    sub = re.search(r'Sub\s*-?\s*Topic\s*[-:–]?\s*(.*)', text)
    ans = re.search(r'Ans\.?\s*[:\-]?\s*(.*?)(?=\n\s*Explanation|\Z)', text, re.S)
    exp = re.search(r'Explanation\s*[:\-]?\s*(.*)', text, re.S)
    a = ans.group(1).strip() if ans else re.sub(r'\s+', ' ', text).strip()
    return (sub.group(1).strip() if sub else ''), a, (exp.group(1).strip() if exp else '')
FIG = re.compile(r'(given (figure|picture|abacus|image|objects?|boxes|table|grid|diagram|map|clock)|colour|color|picture|abacus|draw|shade|map|label the|count the|look at|match|tick|circle|beads|tally|figure)', re.I)
from difflib import SequenceMatcher
def ss_preview(r, des, maxq):
    return split_numbered(ocr_text(r['sol']), maxq)
def realign(qs, des, ss):
    """Question numbers are sometimes lost by OCR, shifting question text against the key.
    Pick the shift that best matches the solution's answer text with the keyed option."""
    keyed = [(d['qno'], (d.get('key') or '').strip()[:1].upper()) for d in des if (d.get('key') or '').strip()[:1].upper() in ('A','B','C','D')]
    def score(shift):
        sc = 0
        for n, k in keyed:
            stem, opts = split_options(qs.get(n + shift, ''))
            sol = re.sub(r'^\(?[A-D]\)\s*', '', parse_sol(ss.get(n, ''))[1])
            if opts and sol:
                sc += SequenceMatcher(None, opts['ABCD'.index(k)].lower(), sol.lower()[:len(opts['ABCD'.index(k)]) + 5]).ratio() > 0.6
        return sc
    best = max((-2, -1, 0, 1, 2), key=lambda s: (score(s), s == 0))
    if best == 0 or score(best) <= score(0):
        return qs
    return {n: qs[n + best] for n in range(1, max(qs) + 1) if n + best in qs}
def build():
    man = json.load(open('manifest.json')); bank = {}; stats = []
    for r in man:
        if 'que' not in r or 'sol' not in r or 'des' not in r: continue
        subject = SUBJ.get(r['subject'], r['subject'])
        title, _, des = parse_descriptor(r['des'])
        maxq = max(d['qno'] for d in des)
        qs = split_numbered(ocr_text(r['que']), maxq)
        qs = realign(qs, des, ss_preview(r, des, maxq))
        sl = ocr_text(r['sol'])
        nmcq = sum(1 for d in des if (d.get('key') or '').strip()[:1].upper() in ('A','B','C','D') and d.get('key'))
        ss = split_numbered(sl, maxq)
        if nmcq:
            later = split_numbered(sl, maxq, start=nmcq + 1)
            if len(later) > len([k for k in ss if k > nmcq]):
                ss = {**{k: v for k, v in ss.items() if k <= nmcq}, **later}
        paper_id = f"GMe-C{r['cls']}-{r['subject']}{('-' + r['variant'].replace(' ', '')) if r['variant'] else ''}".replace('&', 'n').replace(' ', '')
        agree = tot = 0
        for d in des:
            n = d['qno']; qtext = qs.get(n, ''); stem, opts = split_options(qtext)
            sub, ans, exp = parse_sol(ss.get(n, ''))
            key = (d.get('key') or '').strip().upper()[:1]
            key = key if key in 'ABCD' and key else None
            m = re.match(r'^\(?([A-D])\)', ans)
            if not key and m and opts:
                key = m.group(1)        # descriptor without an options column: take the key from the solution
            if key:
                tot += 1; agree += bool(m and m.group(1) == key)
            if key and opts:
                answer = f"{key}. {opts['ABCD'.index(key)]}"
            elif key:
                answer = key + (('. ' + ans[m.end():].strip()) if m else '')
            else:
                answer = ans
            marks = d.get('marks') or 1
            qtype = 'mcq' if key else ('long' if marks >= 4 else 'short')
            item = dict(subject=subject, cls=r['cls'], paper_id=paper_id, variant=r['variant'], qno=n, type=qtype,
                        marks=int(marks) if float(marks).is_integer() else marks, chapter=d.get('topic') or 'General',
                        subtopic=d.get('subtopic') or sub, descriptor=d.get('descriptor', ''), section=d.get('section'),
                        question=stem if stem else (d.get('descriptor') or ''), options=opts, answer=answer,
                        explanation=exp or d.get('descriptor', ''), language='hi' if 'Hindi' in subject else 'en')
                        
            core = re.sub(r'[^0-9A-Za-z\u0900-\u097F]', '', ans)
            if qtype != 'mcq' and (not core or len(core) < 0.4 * len(ans.replace(' ', ''))):
                ans = ''; item['answer'] = ''          # OCR garbage (e.g. answer grids) -> no usable key
            item['has_diagram'] = bool(FIG.search(item['descriptor'] + ' ' + stem)) or len(stem) < 12 or not ans
            if qtype == 'mcq' and not opts: item['has_diagram'] = True
            bank.setdefault(subject, []).append(item)
        stats.append(dict(paper=paper_id, questions=len(des), q_found=sum(1 for d in des if d['qno'] in qs),
                          sol_found=sum(1 for d in des if parse_sol(ss.get(d['qno'], ''))[1]), mcq_key_agree=f'{agree}/{tot}'))
    return bank, stats
if __name__ == '__main__':
    out = sys.argv[1]; os.makedirs(out, exist_ok=True)
    bank, stats = build()
    for s, items in bank.items():
        json.dump(items, open(os.path.join(out, s.replace(' ', '_').replace('&', 'and') + '.json'), 'w'), ensure_ascii=False, indent=1)
    json.dump(stats, open('ingest_stats.json', 'w'), indent=1)
    Q = sum(x['questions'] for x in stats); print('papers', len(stats), 'questions', Q,
        'q_text', sum(x['q_found'] for x in stats), 'answers', sum(x['sol_found'] for x in stats),
        'mcq agree', sum(int(x['mcq_key_agree'].split('/')[0]) for x in stats), '/', sum(int(x['mcq_key_agree'].split('/')[1]) for x in stats))
    for x in stats: print(x)
    for s, it in bank.items(): print(s, len(it), 'text-only usable:', sum(not i['has_diagram'] for i in it))
