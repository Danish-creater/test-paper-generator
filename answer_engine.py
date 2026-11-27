"""Answer generator.

For every question in a paper it produces a model answer, an explanation and a marking rubric
(key points / keywords used by the handwritten-answer checker).

Strategy, in order:
  1. the question already carries an answer (bank, GMe dataset solutions, computed templates)
  2. a rule-based solver for arithmetic-style questions (expressions, profit/loss, percentages,
     unitary method, Roman numerals, number names, before/after, place value ...)
  3. retrieval: the most similar solved question in the bank (TF-IDF cosine)
  4. optional LLM (only if ANTHROPIC_API_KEY is set)
"""
import json
import math
import os
import re
import urllib.request
from fractions import Fraction

STOP = set("""a an the of to in on at for and or is are was were be been by with from as that this these those it its
which what who whom whose when where why how do does did not no yes can could should would will shall may might
your you we they he she i me my our their his her them us so than then there here into about over under
write find give name state explain answer following given question each any all one two three marks mark""".split())


def tokens(s):
    return [t for t in re.findall(r"[\wऀ-ॿ]+", str(s).lower()) if t not in STOP and len(t) > 1]


# ------------------------------------------------------------------ rubric
def build_rubric(answer, marks):
    """Split a model answer into key points and keywords for partial marking."""
    text = re.sub(r"^[A-D]\.\s*", "", str(answer or "").strip())
    pts = [p.strip(" .;-") for p in re.split(r"\n|(?<=[.;])\s+|\(\w{1,4}\)\s*|\b[ivx]{1,4}\.\s", text) if p and len(p.strip()) > 2]
    if not pts:
        pts = [text] if text else []
    keywords = []
    for t in tokens(text):
        if t not in keywords:
            keywords.append(t)
    return {"points": pts[:12], "keywords": keywords[:25], "marks": marks}


# ------------------------------------------------------------------ solver
ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def number_name(n):
    """Indian system number name."""
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + ("-" + ONES[n % 10] if n % 10 else "")
    if n < 1000:
        return ONES[n // 100] + " hundred" + (" " + number_name(n % 100) if n % 100 else "")
    for div, name in ((10 ** 7, "crore"), (10 ** 5, "lakh"), (1000, "thousand")):
        if n >= div:
            return number_name(n // div) + " " + name + (" " + number_name(n % div) if n % div else "")
    return str(n)


def roman(n):
    vals = [(1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"), (40, "XL"),
            (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]
    out = ""
    for v, s in vals:
        while n >= v:
            out += s
            n -= v
    return out


def _nums(s):
    return [float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*\.?\d*", s)]


def _fmt(x):
    x = float(x)
    return str(int(round(x))) if abs(x - round(x)) < 1e-9 else f"{x:.2f}".rstrip("0").rstrip(".")


def _safe_eval(expr):
    expr = expr.replace("×", "*").replace("x", "*").replace("÷", "/").replace("−", "-").replace("–", "-")
    expr = expr.replace("[", "(").replace("]", ")").replace("{", "(").replace("}", ")")
    if not re.fullmatch(r"[\d\s+\-*/().]+", expr) or len(expr) > 80:
        return None
    try:
        v = eval(compile(expr, "<e>", "eval"), {"__builtins__": {}}, {})
        return float(v)
    except Exception:
        return None


def solve(question):
    """Return (answer, explanation) for questions the rule-based solver understands, else None."""
    q = " ".join(str(question).split())
    ql = q.lower()
    n = _nums(q)
    m = re.search(r"roman numeral[s]? for\s*([\d,]+)", ql)
    if m:
        v = int(m.group(1).replace(",", ""))
        if v < 4000:
            return roman(v), f"{v} = {roman(v)} in Roman numerals."
    m = re.search(r"number name (?:for|of)\s*([\d,]+)", ql)
    if m:
        v = int(m.group(1).replace(",", ""))
        return number_name(v).capitalize(), f"{v:,} written in words (Indian system)."
    if "profit" in ql and "c.p" in ql and "s.p" in ql and len(n) >= 2:
        cp, sp = n[0], n[-1]
        extra = n[1] if len(n) >= 3 and "overhead" in ql else 0
        cp += extra
        if "percent" in ql or "%" in ql and "profit %" in ql:
            return f"{_fmt((sp - cp) / cp * 100)}%", f"Profit% = (S.P. − C.P.)/C.P. × 100 with C.P. = {_fmt(cp)}, S.P. = {_fmt(sp)}."
        return f"₹{_fmt(sp - cp)}", f"Profit = S.P. − C.P. = {_fmt(sp)} − {_fmt(cp)} = {_fmt(sp - cp)}."
    if "loss" in ql and "c.p" in ql and "s.p" in ql and len(n) >= 2:
        cp, sp = n[0], n[-1]
        if len(n) >= 3 and "overhead" in ql:
            cp += n[1]
        return f"₹{_fmt(cp - sp)}", f"Loss = C.P. − S.P. = {_fmt(cp)} − {_fmt(sp)} = {_fmt(cp - sp)}."
    m = re.search(r"(\d[\d,]*)\s+\w+.*?in\s+(\d+)\s+(days|hours|minutes|weeks).*?how many.*?in\s+(\d+)", ql)
    if m:
        a, d1, d2 = float(m.group(1).replace(",", "")), float(m.group(2)), float(m.group(4))
        return _fmt(a / d1 * d2), f"Unitary method: {_fmt(a)} ÷ {_fmt(d1)} × {_fmt(d2)} = {_fmt(a / d1 * d2)}."
    m = re.search(r"(\d+(?:\.\d+)?)\s*%\s*of\s*([\d,]+(?:\.\d+)?)", ql)
    if m:
        v = float(m.group(1)) * float(m.group(2).replace(",", "")) / 100
        return _fmt(v), f"{m.group(1)}% of {m.group(2)} = {_fmt(v)}."
    m = re.search(r"number (just )?after\s*([\d,]+)", ql)
    if m:
        v = int(m.group(2).replace(",", "")) + 1
        return str(v), "Add one to get the number just after."
    m = re.search(r"number (just )?before\s*([\d,]+)", ql)
    if m:
        v = int(m.group(2).replace(",", "")) - 1
        return str(v), "Subtract one to get the number just before."
    m = re.search(r"(simplify|evaluate|solve|find the value of)\s*:?\s*([\d\s+\-−–×x÷*/()\[\]{}.]+)$", ql)
    if m:
        v = _safe_eval(m.group(2))
        if v is not None:
            return _fmt(v), f"Using BODMAS: {m.group(2).strip()} = {_fmt(v)}."
    m = re.search(r"(?:lcm|l\.c\.m\.?) of\s*([\d,\sand]+)", ql)
    if m:
        vs = [int(x) for x in re.findall(r"\d+", m.group(1))]
        if vs:
            l = 1
            for v in vs:
                l = l * v // math.gcd(l, v)
            return str(l), f"LCM of {', '.join(map(str, vs))} = {l}."
    m = re.search(r"(?:hcf|h\.c\.f\.?|gcd) of\s*([\d,\sand]+)", ql)
    if m:
        vs = [int(x) for x in re.findall(r"\d+", m.group(1))]
        if vs:
            h = 0
            for v in vs:
                h = math.gcd(h, v)
            return str(h), f"HCF of {', '.join(map(str, vs))} = {h}."
    m = re.search(r"place value of\s*(\d)\s*in\s*([\d,]+)", ql)
    if m:
        d, num = m.group(1), m.group(2).replace(",", "")
        i = num.rfind(d)
        if i >= 0:
            v = int(d) * 10 ** (len(num) - 1 - i)
            return str(v), f"Place value of {d} in {num} = {v}."
    return None


def solve_mcq(item):
    """Solve an MCQ with the rule solver and pick the matching option."""
    sol = solve(item["question"])
    if not sol or not item.get("options"):
        return None
    target = norm(sol[0])
    tn = _nums(sol[0])
    for i, o in enumerate(item["options"]):
        on = _nums(o)
        if norm(o) == target or (tn and on and abs(on[0] - tn[0]) < 1e-6 and len(on) == 1):
            return f"{'ABCD'[i]}. {o}", sol[1]
    return None


def norm(s):
    s = str(s).lower().replace("₹", "").replace("rs.", "").replace(",", "")
    return re.sub(r"[^\wऀ-ॿ%.]+", " ", s).strip()


# ------------------------------------------------------------------ retrieval
class Retriever:
    def __init__(self, items):
        self.items = [it for it in items if it.get("answer") and it.get("question")]
        self.vec = None
        if self.items:
            from sklearn.feature_extraction.text import TfidfVectorizer
            self.vec = TfidfVectorizer(token_pattern=r"(?u)[\wऀ-ॿ]{2,}", ngram_range=(1, 2), sublinear_tf=True)
            self.mat = self.vec.fit_transform([it["question"] for it in self.items])

    def nearest(self, question, subject=None, exclude=None, min_score=0.55):
        if self.vec is None:
            return None
        sims = (self.mat @ self.vec.transform([question]).T).toarray().ravel()
        for i in sims.argsort()[::-1][:10]:
            it = self.items[i]
            if exclude is not None and it is exclude:
                continue
            if subject and it["subject"] != subject:
                continue
            if sims[i] >= min_score:
                return it, float(sims[i])
            break
        return None


# ------------------------------------------------------------------ LLM (optional)
def llm_answer(item):
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return None
    opts = "\n".join(f"({'ABCD'[i]}) {o}" for i, o in enumerate(item.get("options") or []))
    prompt = (f"You are a school examiner. Subject: {item.get('subject')} (class {item.get('cls', 12)}). "
              f"Question ({item.get('marks')} marks):\n{item['question']}\n{opts}\n\n"
              "Reply as JSON with keys answer (for MCQ start with the option letter), explanation, points (list of marking points).")
    body = json.dumps({"model": os.environ.get("ANSWER_MODEL", "claude-sonnet-4-5"), "max_tokens": 800,
                       "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            txt = json.load(r)["content"][0]["text"]
        data = json.loads(txt[txt.find("{"): txt.rfind("}") + 1])
        return data
    except Exception:
        return None


# ------------------------------------------------------------------ public API
_RETRIEVER = None


def init(bank_items):
    global _RETRIEVER
    _RETRIEVER = Retriever(bank_items)


def generate_answer(item, use_existing=True, exclude_self=False):
    """Return dict(answer, explanation, rubric, method)."""
    marks = item.get("marks", 1)
    if use_existing and item.get("answer"):
        return dict(answer=item["answer"], explanation=item.get("explanation", ""),
                    rubric=build_rubric(item["answer"], marks), method="answer key")
    res = solve_mcq(item) if item.get("options") else solve(item.get("question", ""))
    if res:
        return dict(answer=res[0], explanation=res[1], rubric=build_rubric(res[0], marks), method="solver")
    if _RETRIEVER:
        hit = _RETRIEVER.nearest(item.get("question", ""), item.get("subject"), exclude=item if exclude_self else None)
        if hit:
            it, score = hit
            return dict(answer=it["answer"], explanation=it.get("explanation", ""), rubric=build_rubric(it["answer"], marks),
                        method=f"similar solved question ({score:.2f})")
    data = llm_answer(item)
    if data and data.get("answer"):
        rub = build_rubric(data["answer"], marks)
        if data.get("points"):
            rub["points"] = list(data["points"])[:12]
        return dict(answer=data["answer"], explanation=data.get("explanation", ""), rubric=rub, method="LLM")
    return dict(answer="", explanation="No automatic answer — teacher to supply.", rubric=build_rubric("", marks), method="none")


def ensure_answers(questions):
    for q in questions:
        r = generate_answer(q)
        q["answer"] = r["answer"]
        q["explanation"] = q.get("explanation") or r["explanation"]
        q["rubric"] = r["rubric"]
        q["answer_method"] = r["method"]
    return questions
