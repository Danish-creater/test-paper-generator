"""Mark a student's answer against the model answer / rubric produced by answer_engine."""
import re
from difflib import SequenceMatcher

from answer_engine import norm, tokens, _nums


OCR_LETTER = {"G": "C", "6": "C", "@": "C", "€": "C", "©": "C", "8": "B", "3": "B", "R": "B", "13": "B",
              "4": "A", "&": "A", "0": "D", "O": "D", "P": "D"}


def _letter(s):
    s = str(s).strip().strip("|!.")
    core = re.sub(r"[(){}\[\]\s.]", "", s)
    if len(core) == 1 and core.upper() in "ABCD":
        return core.upper()
    if len(core) <= 2 and core.upper() in OCR_LETTER:
        return OCR_LETTER[core.upper()]
    m = re.match(r"^\(?\s*([A-Da-d])\s*[).:\]]?(\s|$)", s)
    if m:
        return m.group(1).upper()
    m = re.match(r"^option\s*\(?([A-Da-d])", s, re.I)
    return m.group(1).upper() if m else None


def _sim(a, b):
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def _fuzzy_in(word, words):
    if word in words:
        return 1.0
    best = 0.0
    for w in words:
        if abs(len(w) - len(word)) <= 3 and w[:1] == word[:1]:
            best = max(best, SequenceMatcher(None, w, word).ratio())
    return 1.0 if best >= 0.8 else 0.0      # tolerate small spelling / OCR slips


def round_half(x):
    return round(x * 2) / 2


def grade(q, student):
    """Return dict(awarded, max, verdict, feedback)."""
    marks = float(q.get("marks", 1))
    student = (student or "").strip()
    key = str(q.get("answer") or "")
    if not student:
        return dict(awarded=0.0, max=marks, verdict="unanswered", feedback="No answer found for this question.")
    if not key:
        return dict(awarded=None, max=marks, verdict="manual", feedback="No answer key — needs teacher review.")

    # ---- multiple choice: letter or option text
    if q.get("type") == "mcq" or q.get("options"):
        kl = _letter(key)
        sl = _letter(student)
        if sl is None and q.get("options"):
            sims = [_sim(student, o) for o in q["options"]]
            if max(sims) > 0.75:
                sl = "ABCD"[sims.index(max(sims))]
        ok = sl is not None and sl == kl
        return dict(awarded=marks if ok else 0.0, max=marks, verdict="correct" if ok else "wrong",
                    feedback=f"Chose {sl or '?'}; correct option is {kl}.")

    key_body = re.sub(r"^[A-D]\.\s*", "", key)
    # ---- numeric answers
    kn, sn = _nums(key_body), _nums(student)
    if kn and len(norm(re.sub(r"[\d.,₹%]", "", key_body))) < 6:
        hit = sum(1 for k in kn if any(abs(k - s) < 1e-6 for s in sn))
        frac = hit / len(kn)
        aw = round_half(marks * frac)
        return dict(awarded=aw, max=marks, verdict="correct" if frac == 1 else ("partial" if aw else "wrong"),
                    feedback=f"{hit}/{len(kn)} expected values present.")

    # ---- short text answers: overall similarity
    sim = _sim(student, key_body)
    if marks <= 1 or len(tokens(key_body)) <= 4:
        st = set(tokens(student))
        kw = tokens(key_body)
        cover = sum(_fuzzy_in(k, st) for k in kw) / len(kw) if kw else 0
        score = max(sim, cover)
        aw = marks if score >= 0.75 else (round_half(marks / 2) if score >= 0.5 and marks > 1 else 0.0)
        return dict(awarded=aw, max=marks, verdict="correct" if aw == marks else ("partial" if aw else "wrong"),
                    feedback=f"Match with model answer {score:.0%}.")

    # ---- descriptive answers: keyword / key-point coverage
    rub = q.get("rubric") or {}
    kw = rub.get("keywords") or tokens(key_body)
    st = set(tokens(student))
    cover = sum(_fuzzy_in(k, st) for k in kw) / len(kw) if kw else 0
    pts = rub.get("points") or []
    pt_hits = sum(1 for p in pts if tokens(p) and sum(_fuzzy_in(t, st) for t in tokens(p)) / len(tokens(p)) >= 0.5)
    pt_cover = pt_hits / len(pts) if pts else cover
    score = max(cover, pt_cover, sim) if cover > 0.15 else sim
    score = min(1.0, score / 0.8)                     # full marks at 80% coverage of the key points
    aw = round_half(marks * score)
    missing = [k for k in kw if not _fuzzy_in(k, st)][:6]
    fb = f"Covers {cover:.0%} of key terms, {pt_hits}/{len(pts) or 1} key points."
    if missing and aw < marks:
        fb += " Missing: " + ", ".join(missing) + "."
    return dict(awarded=aw, max=marks, verdict="correct" if aw == marks else ("partial" if aw else "wrong"), feedback=fb)


def grade_sheet(questions, answers):
    rows, total, maxm, manual = [], 0.0, 0.0, 0
    for q in questions:
        r = grade(q, answers.get(q["no"]))
        r.update(no=q["no"], question=q["question"], student=answers.get(q["no"], ""), key=q.get("answer", ""))
        rows.append(r)
        maxm += r["max"]
        if r["awarded"] is None:
            manual += 1
        else:
            total += r["awarded"]
    return dict(rows=rows, total=total, max=maxm, manual=manual, percent=round(100 * total / maxm, 1) if maxm else 0)
