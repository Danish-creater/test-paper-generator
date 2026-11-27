"""Evaluate the answer generator and the handwritten-answer checker on the GMe dataset.

    python tests/evaluate.py --fonts /path/to/handwriting/fonts --out eval_out

1. Answer generator: coverage on generated papers, solver accuracy and leave-one-out retrieval on the dataset.
2. Handwritten checking: synthetic answer sheets (handwriting fonts + skew, noise, blur, ruled paper, JPEG)
   for simulated students (strong / average / weak) -> OCR -> marking, compared with the true marks.
"""
import argparse
import glob
import json
import os
import random
import re
import sys
import time
from collections import defaultdict
from difflib import SequenceMatcher

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("FLASK_SKIP_BANNER", "1")
import app as A                      # noqa: E402
import answer_engine as AE           # noqa: E402
import handwriting as HW             # noqa: E402
from grader import grade, grade_sheet, _letter  # noqa: E402


# ------------------------------------------------------------------ 1. answer generator
def eval_answer_generator(rng):
    out = {}
    # (a) every question in generated papers gets an answer + rubric
    n_q = n_ans = n_rub = papers = 0
    methods = defaultdict(int)
    for cls, subs in A.CLASS_SUBJECTS.items():
        for s in subs:
            for k in range(3):
                try:
                    p = A.generate_paper(s, "CBSE", "Mixed", 40, "2 Hours", "", A.ALL_TYPES, True, rng.randrange(1 << 30), cls)
                except ValueError:
                    continue
                papers += 1
                for q in p["questions"]:
                    n_q += 1
                    n_ans += bool(str(q.get("answer", "")).strip())
                    n_rub += bool(q.get("rubric", {}).get("keywords") or q.get("rubric", {}).get("points"))
                    methods[q["answer_method"]] += 1
    out["generated_papers"] = papers
    out["questions"] = n_q
    out["with_answer"] = n_ans
    out["with_rubric"] = n_rub
    out["answer_sources"] = dict(methods)

    # (b) rule-based solver vs the dataset key (key hidden from the solver)
    att = cor = 0
    examples = []
    for pid, qs in A.GME_PAPERS.items():
        for it in qs:
            if it["subject"] != "Mathematics" or it["type"] != "mcq" or not it.get("options"):
                continue
            r = AE.solve_mcq(it)
            if not r:
                continue
            att += 1
            ok = r[0][:1] == it["answer"][:1]
            cor += ok
            if len(examples) < 8:
                examples.append(dict(q=it["question"][:90], solver=r[0], key=it["answer"], ok=ok))
    out["solver_maths_mcq"] = dict(attempted=att, correct=cor, examples=examples)

    # (c) leave-one-out: answer each dataset question from *other* solved questions only
    tot = hit = cor = 0
    for pid, qs in A.GME_PAPERS.items():
        for it in qs:
            if not it.get("answer") or not it.get("question") or it.get("has_diagram"):
                continue
            tot += 1
            r = AE.generate_answer(it, use_existing=False, exclude_self=True)
            if r["method"] == "none":
                continue
            hit += 1
            if it["type"] == "mcq":
                cor += r["answer"][:1] == it["answer"][:1]
            else:
                cor += SequenceMatcher(None, AE.norm(r["answer"]), AE.norm(it["answer"])).ratio() > 0.8
    out["leave_one_out"] = dict(questions=tot, answered=hit, correct=cor)
    return out


# ------------------------------------------------------------------ 2. synthetic handwriting
def wrong_answer(q, pool, rng):
    if q.get("options"):
        k = _letter(q["answer"])
        return rng.choice([c for c in "ABC" if c != k])
    if AE._nums(q["answer"]) and len(AE.norm(re.sub(r"[\d.,₹%]", "", q["answer"]))) < 6:
        return re.sub(r"\d+", lambda m: str(int(m.group()) + rng.randint(1, 9)), q["answer"])
    other = rng.choice(pool)
    return re.sub(r"^[A-D]\.\s*", "", other["answer"])


def student_answers(questions, profile, rng):
    """profile = probability of answering a question correctly."""
    pool = [q for q in questions if not q.get("options")] or questions
    ans, truth = {}, {}
    for q in questions:
        r = rng.random()
        if r < 0.05 and profile < 0.9:
            continue                                   # left blank
        body = re.sub(r"^[A-D]\.\s*", "", str(q["answer"])) if not q.get("options") else _letter(q["answer"])
        if r < profile:
            if q.get("options") and rng.random() < 0.3:
                body = f"({body})"                     # some students write (B)
            ans[q["no"]] = body
            truth[q["no"]] = "correct"
        else:
            ans[q["no"]] = wrong_answer(q, pool, rng)
            truth[q["no"]] = "wrong"
    return ans, truth


def wrap(draw, text, font, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if draw.textlength(t, font=font) > width and cur:
            lines.append(cur)
            cur = w
        else:
            cur = t
    if cur:
        lines.append(cur)
    return lines or [""]


def render_sheet(answers, font_path, rng, hindi=False):
    """Render answers as a photographed handwritten page. Returns list of BGR images."""
    W, H, margin = 1654, 2339, 140            # A4 at 200 dpi
    size = rng.randint(40, 48)
    font = ImageFont.truetype(font_path, size)
    pages, y = [], None
    ink = rng.choice([(20, 30, 120), (25, 25, 25), (10, 40, 90)])
    line_gap = int(size * 1.55)

    def new_page():
        img = Image.new("RGB", (W, H), (rng.randint(240, 252),) * 3)
        d = ImageDraw.Draw(img)
        for yy in range(200, H - 80, line_gap):    # ruled paper
            d.line([(60, yy + int(size * 1.1)), (W - 60, yy + int(size * 1.1))], fill=(170, 195, 225), width=2)
        d.line([(margin - 30, 0), (margin - 30, H)], fill=(225, 150, 150), width=2)
        return img, d

    img, d = new_page()
    y = 200
    for no in sorted(answers):
        text = f"{no}. {answers[no]}"
        for i, line in enumerate(wrap(d, text, font, W - 2 * margin - 40)):
            if y > H - 160:
                pages.append(img)
                img, d = new_page()
                y = 200
            x = margin + rng.randint(-8, 8) + (40 if i else 0)
            for ch_word in line.split(" "):                 # per-word baseline jitter
                d.text((x, y + rng.randint(-3, 3)), ch_word, font=font, fill=ink)
                x += d.textlength(ch_word + " ", font=font) + rng.randint(-2, 5)
            y += line_gap
    pages.append(img)
    out = []
    for p in pages:
        a = np.array(p)[:, :, ::-1].copy()
        h, w = a.shape[:2]
        ang = rng.uniform(-2.5, 2.5)                       # camera skew + perspective
        M = cv2.getRotationMatrix2D((w / 2, h / 2), ang, rng.uniform(0.97, 1.0))
        a = cv2.warpAffine(a, M, (w, h), borderValue=(200, 200, 200))
        src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
        j = lambda: rng.uniform(-25, 25)
        dst = np.float32([[j(), j()], [w + j(), j()], [w + j(), h + j()], [j(), h + j()]])
        a = cv2.warpPerspective(a, cv2.getPerspectiveTransform(src, dst), (w, h), borderValue=(190, 190, 190))
        grad = np.tile(np.linspace(rng.uniform(0.8, 0.95), 1.0, w), (h, 1))[:, :, None]   # uneven lighting
        a = np.clip(a * grad + np.random.default_rng(rng.randint(0, 1 << 30)).normal(0, 6, a.shape), 0, 255).astype(np.uint8)
        a = cv2.GaussianBlur(a, (3, 3), rng.uniform(0.3, 1.0))
        ok, enc = cv2.imencode(".jpg", a, [cv2.IMWRITE_JPEG_QUALITY, rng.randint(55, 85)])
        out.append(cv2.imdecode(enc, cv2.IMREAD_COLOR))
    return out


def cer(a, b):
    a, b = " ".join(a.split()), " ".join(b.split())
    return 1 - SequenceMatcher(None, a, b).ratio() if (a or b) else 0.0


def eval_handwriting(rng, fonts, hfonts, out_dir, n_papers):
    sheets = []
    # original dataset papers (text-answerable questions) + generated papers
    orig = [pid for pid, qs in A.GME_PAPERS.items() if sum(1 for q in qs if not q.get("has_diagram") and q.get("answer")) >= 8]
    rng.shuffle(orig)
    for pid in orig[: n_papers]:
        qs = [dict(q, no=q["qno"]) for q in sorted(A.GME_PAPERS[pid], key=lambda x: x["qno"]) if not q.get("has_diagram") and q.get("answer")]
        AE.ensure_answers(qs)
        sheets.append((pid, qs, qs[0]["subject"].startswith("Hindi")))
    for cls, subs in A.CLASS_SUBJECTS.items():
        s = rng.choice(subs)
        try:
            p = A.generate_paper(s, "CBSE", "Mixed", 40, "2 Hours", "", A.ALL_TYPES, True, rng.randrange(1 << 30), cls)
        except ValueError:
            continue
        sheets.append((f"generated C{cls} {s}", p["questions"], p["hindi"]))

    stats = defaultdict(float)
    per_sheet, samples = [], 0
    by_font = defaultdict(lambda: [0, 0])
    for title, qs, hindi in sheets:
        for profile_name, profile in (("strong", 0.92), ("average", 0.65), ("weak", 0.35)):
            ans, truth = student_answers(qs, profile, rng)
            fp = rng.choice(hfonts if hindi and hfonts else fonts)
            pages = render_sheet(ans, fp, rng, hindi)
            if samples < 4:
                cv2.imwrite(os.path.join(out_dir, f"sample_sheet_{samples + 1}.jpg"), pages[0])
                samples += 1
            t0 = time.time()
            text = HW.read_sheet(pages, "hin+eng" if hindi else "eng", "tesseract")
            stats["ocr_seconds"] += time.time() - t0
            stats["pages"] += len(pages)
            got = HW.parse_answers(text, [q["no"] for q in qs])
            ideal = grade_sheet(qs, ans)          # marking from the true (typed) answers
            auto = grade_sheet(qs, got)           # marking from the photographed sheet
            for ri, rt in zip(ideal["rows"], auto["rows"]):
                if ri["awarded"] is None:
                    continue
                stats["questions"] += 1
                stats["seg_found"] += (rt["no"] in got) == (rt["no"] in ans)
                same = abs((rt["awarded"] or 0) - ri["awarded"]) < 1e-9
                stats["agree"] += same
                by_font[os.path.basename(fp)][0] += same
                by_font[os.path.basename(fp)][1] += 1
                if ri["no"] in truth:
                    stats["truth_q"] += 1
                    t_ok = truth[ri["no"]] == "correct"
                    stats["key_grader_ok"] += (ri["awarded"] == ri["max"]) == t_ok
                if ri["no"] in ans and rt["no"] in got:
                    stats["cer_sum"] += cer(got[rt["no"]], str(ans[ri["no"]]))
                    stats["cer_n"] += 1
            per_sheet.append(dict(sheet=title, student=profile_name, font=os.path.basename(fp), true_marks=ideal["total"],
                                  auto_marks=auto["total"], max=ideal["max"], answers_found=f"{len(got)}/{len(ans)}"))
    return stats, per_sheet, dict(by_font)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fonts", required=True)
    ap.add_argument("--out", default="eval_out")
    ap.add_argument("--papers", type=int, default=12)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    rng = random.Random(a.seed)
    fonts = [f for f in glob.glob(os.path.join(a.fonts, "*latin*.ttf"))]
    hfonts = [f for f in glob.glob(os.path.join(a.fonts, "*devanagari*.ttf"))]
    ag = eval_answer_generator(rng)
    print(json.dumps(ag, indent=1, ensure_ascii=False))
    st, rows, by_font = eval_handwriting(rng, fonts, hfonts, a.out, a.papers)
    abs_err = [abs(r["true_marks"] - r["auto_marks"]) for r in rows]
    summary = dict(
        sheets=len(rows), pages=int(st["pages"]), questions=int(st["questions"]),
        answer_segmentation_accuracy=round(st["seg_found"] / st["questions"], 3),
        question_mark_agreement=round(st["agree"] / st["questions"], 3),
        grader_vs_truth_on_typed_answers=round(st["key_grader_ok"] / st["truth_q"], 3),
        char_error_rate=round(st["cer_sum"] / max(1, st["cer_n"]), 3),
        mean_abs_total_error=round(float(np.mean(abs_err)), 2),
        mean_max_marks=round(float(np.mean([r["max"] for r in rows])), 1),
        sheets_within_10pct=round(float(np.mean([e <= 0.1 * r["max"] for e, r in zip(abs_err, rows)])), 3),
        ocr_seconds_per_page=round(st["ocr_seconds"] / st["pages"], 2),
        agreement_by_font={k: round(v[0] / v[1], 3) for k, v in by_font.items()})
    print(json.dumps(summary, indent=1))
    json.dump(dict(answer_generator=ag, handwriting=summary, sheets=rows), open(os.path.join(a.out, "results.json"), "w"), indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
