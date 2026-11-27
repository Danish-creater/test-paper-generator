import json, os, subprocess, hashlib, sys
from concurrent.futures import ThreadPoolExecutor
m = json.load(open('manifest.json'))
os.makedirs('ocr', exist_ok=True); os.makedirs('img', exist_ok=True)
jobs = []
for r in m:
    lang = 'hin+eng' if r['subject'].startswith('Hindi') else 'eng'
    for k in ('que', 'sol'):
        if k in r: jobs.append((r[k], lang))
def run(job):
    pdf, lang = job
    h = hashlib.md5(pdf.encode()).hexdigest()[:10]
    out = f'ocr/{h}.json'
    if os.path.exists(out): return
    pre = f'img/{h}'
    subprocess.run(['pdftoppm', '-r', '250', '-gray', '-png', pdf, pre], check=True)
    pages = sorted(f for f in os.listdir('img') if f.startswith(h))
    texts = []
    for p in pages:
        t = subprocess.run(['tesseract', f'img/{p}', '-', '-l', lang, '--psm', '4'], capture_output=True, text=True).stdout
        texts.append(t)
    json.dump({'pdf': pdf, 'pages': texts, 'images': [f'img/{p}' for p in pages]}, open(out, 'w'), ensure_ascii=False)
    print('done', os.path.basename(pdf), len(pages), flush=True)
with ThreadPoolExecutor(2) as ex: list(ex.map(run, jobs))
