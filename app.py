import json
import os
import random
import re
import secrets
from collections import Counter
from datetime import datetime
from io import BytesIO
from xml.sax.saxutils import escape

from flask import Flask, g, render_template, request, send_file, flash, redirect, url_for
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak

from auth import init_auth, login_required
from generators import TEMPLATES
from extra_bank import EXTRA
import answer_engine
import handwriting
from grader import grade_sheet

BASE = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__)
init_auth(app)

SUBJECTS = ["Physics", "Chemistry", "Biology", "Mathematics", "Computer Science",
            "Economics", "Accountancy", "English", "Hindi"]
BOARDS = ["CBSE", "ISC", "State Board"]
MARK_OPTIONS = [20, 30, 40, 50, 70, 80, 100]
DURATIONS = ["1 Hour", "1.5 Hours", "2 Hours", "3 Hours"]
TYPE_LABELS = {"mcq": "Multiple Choice", "short": "Short Answer", "long": "Long Answer", "case": "Case / Passage Based"}
ALL_TYPES = ["mcq", "short", "long", "case"]

GROUP_TITLES = {
    "A": "Objective Questions (Multiple Choice / Assertion-Reason)",
    "B": "Very Short Answer Questions",
    "C": "Short Answer Questions",
    "D": "Case-Based / Passage-Based Questions",
    "E": "Long Answer Questions",
}
DIFF_FRACS = {
    "Mixed":  {"A": .23, "B": .14, "C": .30, "D": .11, "E": .22},
    "Medium": {"A": .23, "B": .14, "C": .30, "D": .11, "E": .22},
    "Easy":   {"A": .35, "B": .22, "C": .28, "D": .05, "E": .10},
    "Hard":   {"A": .12, "B": .10, "C": .26, "D": .17, "E": .35},
}
TEMPLATE_WEIGHT = 3      # how strongly freshly computed questions are preferred over fixed bank questions
MAX_PER_TEMPLATE = 2     # a paper never repeats the same template more than this


# ------------------------------------------------------------------ data
def _letter(ans):
    m = re.match(r"^\(?([A-Da-d])\)?(?:[\s.:)]|$)", str(ans).strip())
    return m.group(1).upper() if m else None


def load_bank():
    bank = {s: [] for s in SUBJECTS}
    folder = os.path.join(BASE, "data", "bank")
    for fn in sorted(os.listdir(folder)):
        if not fn.endswith(".json"):
            continue
        with open(os.path.join(folder, fn), encoding="utf-8") as fh:
            items = json.load(fh)
        for it in items:
            if it.get("has_diagram"):
                continue          # needs a figure that cannot be reproduced in text
            subject = it["subject"]
            if subject not in bank:
                continue
            if it["type"] == "mcq" and (not it.get("options") or _letter(it.get("answer")) is None):
                continue
            it = dict(it)
            it["source"] = f"CBSE {it['year']} paper" if it.get("year") else "CBSE paper"
            bank[subject].append(it)
    gen_folder = os.path.join(BASE, "data", "gen")
    if os.path.isdir(gen_folder):
        for fn in sorted(os.listdir(gen_folder)):
            if not fn.endswith(".json"):
                continue
            with open(os.path.join(gen_folder, fn), encoding="utf-8") as fh:
                items = json.load(fh)
            for it in items:
                if it["subject"] not in bank:
                    continue
                if it["type"] == "mcq" and (not it.get("options") or len(it["options"]) != 4 or _letter(it.get("answer")) is None):
                    continue
                it = dict(it)
                it["source"] = "New practice question"
                bank[it["subject"]].append(it)
    for it in EXTRA:
        bank[it["subject"]].append(it)
    for items in bank.values():
        for it in items:
            it.setdefault("cls", 12)
    return bank


def load_gme():
    """Class 1-8 GMe dataset (questions + answer keys extracted by tools/ingest.py)."""
    out, papers = {}, {}
    folder = os.path.join(BASE, "data", "gme")
    if not os.path.isdir(folder):
        return out, papers
    for fn in sorted(os.listdir(folder)):
        if not fn.endswith(".json"):
            continue
        with open(os.path.join(folder, fn), encoding="utf-8") as fh:
            for it in json.load(fh):
                it = dict(it)
                it["source"] = f"GMe {it['paper_id']} Q{it['qno']}"
                papers.setdefault(it["paper_id"], []).append(it)
                if it.get("has_diagram") or not it.get("answer") or not it.get("question"):
                    continue          # figure-based / unreadable questions are kept only for the original-paper checker
                if it["type"] == "mcq" and (not it.get("options") or _letter(it["answer"]) is None):
                    continue
                out.setdefault((it["cls"], it["subject"]), []).append(it)
    return out, papers


BANK = load_bank()
GME, GME_PAPERS = load_gme()
CLASSES = sorted({c for c, _ in GME}) + [12]
CLASS_SUBJECTS = {c: sorted({s for (k, s) in GME if k == c}) for c in CLASSES if c != 12}
CLASS_SUBJECTS[12] = SUBJECTS
answer_engine.init([q for qs in BANK.values() for q in qs] + [q for qs in GME_PAPERS.values() for q in qs])


def pool_for(cls, subject):
    if cls == 12:
        return BANK.get(subject, []), TEMPLATES.get(subject, [])
    return GME.get((cls, subject), []), []


def topics_map():
    out = {}
    for c, subs in CLASS_SUBJECTS.items():
        for s in subs:
            qs, tpls = pool_for(c, s)
            out[f"{c}|{s}"] = sorted({q["chapter"] for q in qs} | {t["chapter"] for t in tpls})
    return out


TOPICS = topics_map()


# --------------------------------------------------------------- generation
def group_of(item):
    t, m = item["type"], item["marks"]
    if t == "mcq" or m <= 1:
        return "A"
    if t == "case":
        return "D"
    if t == "long":
        return "E"
    return "B" if m == 2 else "C"


def finalize_bank_item(q, rng):
    q = dict(q)
    if q["type"] == "mcq":
        correct_idx = "ABCD".index(_letter(q["answer"]))
        opts = list(q["options"])
        correct = opts[correct_idx]
        if not q["question"].lstrip().lower().startswith("assertion"):
            rng.shuffle(opts)
        q["options"] = opts
        q["answer"] = f"{'ABCD'[opts.index(correct)]}. {correct}"
    return q


def finalize_template_item(item, t):
    item = dict(item)
    item["chapter"] = t["chapter"]
    item["source"] = "Freshly generated"
    if item["type"] == "mcq":
        item["answer"] = f"{item['answer']}. {item['options']['ABCD'.index(item['answer'])]}"
    return item


def generate_paper(subject, board, difficulty, total, duration, topic, types, include_answers, seed, cls=12):
    rng = random.Random(seed)
    pools = {g: [] for g in "ABCDE"}
    bank_items, templates = pool_for(cls, subject)
    for q in bank_items:
        if q["type"] in types and (not topic or q["chapter"] == topic):
            pools[group_of(q)].append(("bank", q))
    for t in templates:
        if t["type"] in types and (not topic or t["chapter"] == topic):
            pools[group_of(t)].extend([("tpl", t)] * TEMPLATE_WEIGHT)
    active = [g for g in "ABCDE" if pools[g]]
    if not active:
        raise ValueError("No questions are available for this subject / chapter / question-type combination.")

    fracs = DIFF_FRACS.get(difficulty, DIFF_FRACS["Mixed"])
    scale = sum(fracs[g] for g in active)
    budget = {g: total * fracs[g] / scale for g in active}

    chosen, used = [], 0
    used_bank, tpl_count, seen_text = set(), Counter(), set()
    group_used = Counter()

    def valid(cands, remaining, cap=None, gu=0, max_tpl=MAX_PER_TEMPLATE):
        out = []
        for kind, d in cands:
            m = d["marks"]
            if m > remaining:
                continue
            if cap is not None and gu + m / 2 > cap:
                continue
            if kind == "bank" and id(d) in used_bank:
                continue
            if kind == "tpl" and tpl_count[d["name"]] >= max_tpl:
                continue
            out.append((kind, d))
        return out

    def take(kind, d):
        nonlocal used
        if kind == "bank":
            item = finalize_bank_item(d, rng)
            used_bank.add(id(d))
        else:
            item = None
            for _ in range(8):
                cand = d["fn"](rng)
                if cand["question"] not in seen_text:
                    item = cand
                    break
            if item is None:
                tpl_count[d["name"]] += 1
                return None
            item = finalize_template_item(item, d)
            tpl_count[d["name"]] += 1
        seen_text.add(item["question"])
        item["group"] = group_of(item)
        chosen.append(item)
        used += item["marks"]
        group_used[item["group"]] += item["marks"]
        return item

    # stage 1: fill each section towards its mark budget (largest sections first)
    for g in ["E", "D", "C", "B", "A"]:
        if g not in active:
            continue
        guard = 0
        while guard < 400:
            guard += 1
            v = valid(pools[g], total - used, budget[g], group_used[g], 2 if total <= 50 else 3)
            if not v:
                break
            take(*rng.choice(v))

    # stage 2: top up with anything that still fits until the total is reached
    guard = 0
    while used < total and guard < 400:
        guard += 1
        allc = [c for g in active for c in pools[g]]
        v = valid(allc, total - used, max_tpl=8)
        if not v:
            break
        take(*rng.choice(v))

    order = {g: i for i, g in enumerate("ABCDE")}
    rng.shuffle(chosen)
    chosen.sort(key=lambda q: order[q["group"]])
    sections, n = [], 0
    letters = iter("ABCDE")
    for g in "ABCDE":
        items = [q for q in chosen if q["group"] == g]
        if not items:
            continue
        for q in items:
            n += 1
            q["no"] = n
        sections.append(dict(letter=next(letters), title=GROUP_TITLES[g], marks=sum(q["marks"] for q in items), items=items))
    answer_engine.ensure_answers(chosen)          # every question gets a model answer + marking rubric
    return dict(cls=cls, subject=subject, board=board, difficulty=difficulty, requested=total, total=used,
                duration=duration, topic=topic or "Full syllabus", date=datetime.now().strftime("%d %b %Y"),
                sections=sections, questions=chosen, include_answers=include_answers, types=types, seed=seed,
                hindi=(subject.startswith("Hindi")))


# --------------------------------------------------------------- request parsing
def read_settings(form):
    try:
        cls = int(form.get("cls", "12"))
    except ValueError:
        cls = 12
    if cls not in CLASS_SUBJECTS:
        cls = 12
    subject = form.get("subject", "")
    if subject not in CLASS_SUBJECTS[cls]:
        subject = CLASS_SUBJECTS[cls][0]
    board = form.get("board", "CBSE")
    if board not in BOARDS:
        board = "CBSE"
    try:
        total = int(form.get("marks", "70"))
    except ValueError:
        total = 70
    if total not in MARK_OPTIONS:
        total = 70
    duration = form.get("duration", "3 Hours")
    if duration not in DURATIONS:
        duration = "3 Hours"
    difficulty = form.get("difficulty", "Mixed")
    if difficulty not in DIFF_FRACS:
        difficulty = "Mixed"
    topic = form.get("topic", "")
    if topic not in TOPICS.get(f"{cls}|{subject}", []):
        topic = ""
    types = [t for t in ALL_TYPES if form.get(t) == "on"]
    answers = form.get("answers") == "on" and g.user is not None and g.user["role"] == "teacher"
    try:
        seed = int(form.get("seed", ""))
    except ValueError:
        seed = secrets.randbelow(2 ** 31)      # a new random paper every time
    return subject, board, difficulty, total, duration, topic, types, answers, seed, cls


@app.route("/", methods=["GET"])
@login_required
def index():
    return render_template("index.html", class_subjects=CLASS_SUBJECTS, classes=CLASSES, boards=BOARDS, marks=MARK_OPTIONS,
                           durations=DURATIONS, topics=TOPICS, gme_papers=sorted(GME_PAPERS))


@app.route("/generate", methods=["POST"])
@login_required
def generate():
    subject, board, difficulty, total, duration, topic, types, answers, seed, cls = read_settings(request.form)
    if not types:
        flash("Please select at least one question type.")
        return redirect(url_for("index"))
    try:
        paper = generate_paper(subject, board, difficulty, total, duration, topic, types, answers, seed, cls)
    except ValueError as e:
        flash(str(e))
        return redirect(url_for("index"))
    if paper["total"] != total:
        flash(f"With the selected options the paper totals {paper['total']} marks (requested {total}).")
    return render_template("paper.html", paper=paper, type_labels=TYPE_LABELS)


# --------------------------------------------------------------------- PDF
FONT_DIR = os.path.join(BASE, "static", "fonts")
pdfmetrics.registerFont(TTFont("DejaVu", os.path.join(FONT_DIR, "DejaVuSans.ttf")))
pdfmetrics.registerFont(TTFont("DejaVu-Bold", os.path.join(FONT_DIR, "DejaVuSans-Bold.ttf")))
pdfmetrics.registerFontFamily("DejaVu", normal="DejaVu", bold="DejaVu-Bold", italic="DejaVu", boldItalic="DejaVu-Bold")


def pdf_text(s):
    s = escape(str(s)).replace("\n", "<br/>")
    return re.sub(r"(?<=\s) ", "&nbsp;", s)


@app.route("/download", methods=["POST"])
@login_required
def download():
    subject, board, difficulty, total, duration, topic, types, answers, seed, cls = read_settings(request.form)
    types = types or ALL_TYPES
    paper = generate_paper(subject, board, difficulty, total, duration, topic, types, answers, seed, cls)
    styles = getSampleStyleSheet()
    title = ParagraphStyle("T", parent=styles["Title"], fontName="DejaVu-Bold", fontSize=16, leading=20, spaceAfter=8)
    h = ParagraphStyle("H", parent=styles["Heading3"], fontName="DejaVu-Bold", fontSize=11, leading=14, spaceBefore=8, spaceAfter=4)
    body = ParagraphStyle("B", parent=styles["BodyText"], fontName="DejaVu", fontSize=9.5, leading=13.5, spaceAfter=4)
    opt = ParagraphStyle("O", parent=body, leftIndent=16)
    story = [Paragraph(f"CLASS {'XII' if paper['cls'] == 12 else paper['cls']} – QUESTION PAPER", title),
             Paragraph(f"<b>Subject:</b> {pdf_text(paper['subject'])} &nbsp;&nbsp; <b>Board:</b> {pdf_text(paper['board'])} &nbsp;&nbsp; <b>Date:</b> {paper['date']}", body),
             Paragraph(f"<b>Chapter:</b> {pdf_text(paper['topic'])} &nbsp;&nbsp; <b>Maximum Marks:</b> {paper['total']} &nbsp;&nbsp; <b>Time:</b> {pdf_text(paper['duration'])}", body),
             Paragraph("<b>General Instructions:</b> Attempt all questions. Read each question carefully. Show steps and working wherever required. Marks are indicated against each question.", body),
             Spacer(1, 6)]
    for sec in paper["sections"]:
        story.append(Paragraph(f"SECTION {sec['letter']} — {pdf_text(sec['title'])} [{sec['marks']} marks]", h))
        for q in sec["items"]:
            story.append(Paragraph(f"<b>Q{q['no']}. [{q['marks']}]</b> ({pdf_text(q['chapter'])}) {pdf_text(q['question'])}", body))
            if q.get("options"):
                for j, o in enumerate(q["options"]):
                    story.append(Paragraph(f"({chr(65+j)}) {pdf_text(o)}", opt))
            story.append(Spacer(1, 3))
    if answers:
        story += [PageBreak(), Paragraph("ANSWER KEY AND MARKING SCHEME", title)]
        for q in paper["questions"]:
            story.append(Paragraph(f"<b>Q{q['no']}.</b> {pdf_text(q['answer'])}", body))
            story.append(Paragraph(f"<i>Marking / explanation:</i> {pdf_text(q['explanation'])}", opt))
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, rightMargin=0.65 * inch, leftMargin=0.65 * inch,
                            topMargin=0.65 * inch, bottomMargin=0.65 * inch)
    doc.build(story)
    buf.seek(0)
    name = subject.lower().replace(" ", "_")
    return send_file(buf, as_attachment=True, download_name=f"class{cls}_{name}_paper.pdf", mimetype="application/pdf")


# ------------------------------------------------------- answer generator + handwritten checking
ALLOWED_UPLOAD = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".pdf")
app.config["MAX_CONTENT_LENGTH"] = 40 * 1024 * 1024


def read_uploads():
    pages = []
    for f in request.files.getlist("sheet"):
        if f and f.filename and f.filename.lower().endswith(ALLOWED_UPLOAD):
            pages += handwriting.load_pages(f.read(), f.filename)
    return pages


def check_and_render(questions, title, hindi):
    pages = read_uploads()
    if not pages:
        flash("Please upload a photo, scan or PDF of the handwritten answer sheet.")
        return redirect(url_for("index"))
    backend = request.form.get("backend") or handwriting.default_backend()
    if backend not in handwriting.BACKENDS:
        backend = "tesseract"
    try:
        text = handwriting.read_sheet(pages, "hin+eng" if hindi else "eng", backend)
    except Exception as e:
        flash(f"Could not read the sheet ({e}).")
        return redirect(url_for("index"))
    answers = handwriting.parse_answers(text, [q["no"] for q in questions])
    result = grade_sheet(questions, answers)
    teacher = g.user is not None and g.user["role"] == "teacher"
    return render_template("check.html", title=title, result=result, ocr_text=text, backend=backend,
                           found=len(answers), show_key=teacher)


@app.route("/check", methods=["POST"])
@login_required
def check_generated():
    """Check a handwritten sheet against a generated paper (rebuilt exactly from its seed)."""
    subject, board, difficulty, total, duration, topic, types, _, seed, cls = read_settings(request.form)
    paper = generate_paper(subject, board, difficulty, total, duration, topic, types or ALL_TYPES, True, seed, cls)
    return check_and_render(paper["questions"], f"{subject} · Class {cls} · paper #{seed}", paper["hindi"])


@app.route("/check-original", methods=["POST"])
@login_required
def check_original():
    """Check a handwritten sheet against one of the original GMe dataset papers."""
    pid = request.form.get("paper_id", "")
    if pid not in GME_PAPERS:
        flash("Unknown paper.")
        return redirect(url_for("index"))
    qs = []
    for it in sorted(GME_PAPERS[pid], key=lambda x: x["qno"]):
        q = dict(it, no=it["qno"])
        qs.append(q)
    answer_engine.ensure_answers(qs)
    return check_and_render(qs, pid, qs[0]["subject"].startswith("Hindi"))


@app.route("/answer", methods=["GET", "POST"])
@login_required
def answer_tool():
    """Answer generator for any typed question (teachers)."""
    result, form = None, {}
    if request.method == "POST":
        if g.user["role"] != "teacher":
            flash("Only teachers can use the answer generator.")
            return redirect(url_for("index"))
        form = request.form
        opts = [o.strip() for o in form.get("options", "").splitlines() if o.strip()][:4]
        try:
            marks = max(1, min(10, int(form.get("marks", "1"))))
        except ValueError:
            marks = 1
        item = dict(question=form.get("question", "").strip(), options=opts or None, marks=marks,
                    subject=form.get("subject") or None, type="mcq" if opts else "short")
        if item["question"]:
            result = answer_engine.generate_answer(item, use_existing=False)
    return render_template("answer.html", result=result, form=form)


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
