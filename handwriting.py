"""Read a handwritten answer sheet (photo, scan or PDF) and split it into answers per question number.

Pipeline: load pages -> grayscale -> deskew -> remove ruled lines / shadows -> binarise -> OCR -> parse.
OCR backends:
  * "tesseract" (default, offline; works best on neat print-style handwriting)
  * "claude"    (vision model; much better on cursive and Hindi handwriting; needs ANTHROPIC_API_KEY)
Students should start every answer on a new line with the question number, e.g. "1. B", "12) vein".
"""
import base64
import io
import json
import os
import re
import subprocess
import tempfile
import urllib.request

import cv2
import numpy as np
from PIL import Image
import pytesseract


def load_pages(data, filename):
    """bytes of an image or PDF -> list of BGR numpy images."""
    if filename.lower().endswith(".pdf") or data[:4] == b"%PDF":
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "in.pdf")
            open(p, "wb").write(data)
            subprocess.run(["pdftoppm", "-r", "200", "-png", p, os.path.join(td, "pg")], check=True)
            return [cv2.imread(os.path.join(td, f)) for f in sorted(os.listdir(td)) if f.startswith("pg")]
    img = np.array(Image.open(io.BytesIO(data)).convert("RGB"))[:, :, ::-1]
    return [img]


def deskew(gray):
    inv = 255 - gray
    thr = cv2.threshold(inv, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)[1]
    lines = cv2.HoughLinesP(thr, 1, np.pi / 720, 200, minLineLength=gray.shape[1] // 3, maxLineGap=20)
    angles = []
    if lines is not None:
        for x1, y1, x2, y2 in np.asarray(lines).reshape(-1, 4):
            a = np.degrees(np.arctan2(y2 - y1, x2 - x1))
            if abs(a) < 15:
                angles.append(a)
    if not angles:
        coords = np.column_stack(np.where(thr > 0))
        if len(coords) < 50:
            return gray
        a = cv2.minAreaRect(coords[:, ::-1].astype(np.float32))[-1]
        a = a - 90 if a > 45 else a
        angles = [a] if abs(a) < 15 else [0]
    angle = float(np.median(angles))
    if abs(angle) < 0.2:
        return gray
    h, w = gray.shape
    M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(gray, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def preprocess(img):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    if max(gray.shape) < 1600:                       # phone thumbnails: upscale for OCR
        f = 1600 / max(gray.shape)
        gray = cv2.resize(gray, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
    gray = deskew(gray)
    bg = cv2.medianBlur(gray, 41)                    # flatten uneven lighting / shadows
    flat = cv2.divide(gray, bg, scale=255)
    bw = cv2.adaptiveThreshold(flat, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 15)
    inv = 255 - bw
    h, w = inv.shape
    # remove ruled lines (horizontal) and margin lines (vertical); faint ruling is usually only partly kept
    hk = cv2.getStructuringElement(cv2.MORPH_RECT, (max(30, w // 40), 1))
    vk = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(60, h // 12)))
    lines = cv2.morphologyEx(inv, cv2.MORPH_OPEN, hk) | cv2.morphologyEx(inv, cv2.MORPH_OPEN, vk)
    inv = cv2.subtract(inv, cv2.dilate(lines, np.ones((3, 1), np.uint8)))
    # drop specks and short dashes left by broken ruling
    n, lab, st, _ = cv2.connectedComponentsWithStats(inv, 8)
    keep = np.zeros(n, bool)
    for i in range(1, n):
        x, y, cw, ch, area = st[i]
        keep[i] = area >= 12 and not (ch <= 4 and cw > 3 * ch)
    inv = np.where(keep[lab], 255, 0).astype(np.uint8)
    return 255 - inv


def text_lines(clean):
    """Split a cleaned page into horizontal text-line strips using the ink projection profile."""
    ink = (clean < 128).astype(np.uint8)
    prof = ink.sum(1)
    thr = max(3, int(0.004 * clean.shape[1]))
    rows = prof > thr
    bands, start = [], None
    for y, on in enumerate(rows):
        if on and start is None:
            start = y
        elif not on and start is not None:
            bands.append([start, y]); start = None
    if start is not None:
        bands.append([start, len(rows)])
    merged = []                                       # merge bands split by descenders / dots
    for b in bands:
        if merged and b[0] - merged[-1][1] < 8 and (b[1] - b[0] < 15 or merged[-1][1] - merged[-1][0] < 15):
            merged[-1][1] = b[1]
        else:
            merged.append(b)
    return [(a, b) for a, b in merged if b - a >= 12]


def ocr_tesseract(img, lang="eng"):
    clean = preprocess(img)
    out = []
    for a, b in text_lines(clean):
        strip = clean[max(0, a - 6): b + 6]
        cols = np.where((strip < 128).sum(0) > 0)[0]
        if not len(cols):
            continue
        strip = strip[:, max(0, cols[0] - 10): cols[-1] + 10]
        strip = cv2.copyMakeBorder(strip, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)
        t = pytesseract.image_to_string(strip, lang=lang, config="--psm 7").strip()
        if t:
            out.append(t)
    return "\n".join(out)


def ocr_claude(img, lang="eng"):
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY is not set")
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
    body = json.dumps({"model": os.environ.get("OCR_MODEL", "claude-sonnet-4-5"), "max_tokens": 4000, "messages": [{
        "role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(buf).decode()}},
            {"type": "text", "text": "Transcribe this handwritten answer sheet exactly as written, line by line. "
                                     "Keep question numbers at the start of lines. Do not correct mistakes. Output only the text."}]}]}).encode()
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)["content"][0]["text"]


BACKENDS = {"tesseract": ocr_tesseract, "claude": ocr_claude}


def default_backend():
    return "claude" if os.environ.get("ANTHROPIC_API_KEY") else "tesseract"


def read_sheet(pages, lang="eng", backend=None):
    fn = BACKENDS[backend or default_backend()]
    return "\n".join(fn(p, lang) for p in pages)


# ------------------------------------------------------------------ parsing
HEAD = re.compile(r"^\s*[|!\[\]]*\s*(?:Q\.?\s*|Ans\.?\s*)?([0-9OoIlSZsagq&%@{}]{1,3})\s*[.):,\-]+\s*(.*)$")
FIX = str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1", "|": "1", "S": "5", "s": "5", "Z": "2", "g": "9", "q": "9"})
SHORT = re.compile(r"^([0-9OoIlSZsgq&%@]{1,2})\s*([A-Da-d(){}@&G68]{1,3})$")   # "6 C", "SB" (dot lost)


LOOSE = re.compile(r"^\s*(\d{1,2})(?=[^\d\s.,])(.*)$")   # "4Ca) Whom" (separator lost)


def _candidate(line, valid):
    """Return (number or None, strength, content) if the line may start an answer, else None."""
    for rx, strength in ((HEAD, 1.0), (SHORT, 1.0), (LOOSE, 0.6)):
        m = rx.match(line)
        if m:
            tok = m.group(1).translate(FIX)
            num = int(tok) if tok.isdigit() and int(tok) in valid else None
            if rx is HEAD and num is None and not any(c.isdigit() for c in m.group(1)) and len(m.group(1)) > 2:
                continue
            return num, strength, m.group(2).strip()
    return None


def parse_answers(text, qnos):
    """Split OCR text into {qno: answer_text}.

    Lines that look like the start of an answer are aligned to the question numbers with dynamic
    programming (answers are written in increasing order). A correctly read number is a strong anchor,
    a misread one still counts as "some answer starts here", so one bad digit does not shift everything.
    """
    order = sorted(set(qnos))
    valid = set(order)
    lines = [l.strip().lstrip("|!_ ").strip() for l in text.splitlines()]
    lines = [l for l in lines if l]
    cands = [(i,) + c for i, l in enumerate(lines) if (c := _candidate(l, valid))]
    m, n = len(cands), len(order)
    NEG = -1e9
    # f[j][k]: best score after the first j candidates, last assigned question index k-1 (k=0: none yet)
    f = [[NEG] * (n + 1) for _ in range(m + 1)]
    back = [[None] * (n + 1) for _ in range(m + 1)]
    f[0][0] = 0.0
    for j in range(m):
        _, num, st, _c = cands[j]
        for k in range(n + 1):
            if f[j][k] == NEG:
                continue
            # candidate is a continuation line
            v = f[j][k] - (0.9 if num is not None else 0.35) * st
            if v > f[j + 1][k]:
                f[j + 1][k], back[j + 1][k] = v, (k, None)
            # candidate starts the answer to question index t
            for t in range(k, min(n, k + 8)):
                v = f[j][k] + st + (2.5 if num == order[t] else (-0.6 if num is not None else 0)) - 0.25 * (t - k)
                if v > f[j + 1][t + 1]:
                    f[j + 1][t + 1], back[j + 1][t + 1] = v, (k, t)
    k = max(range(n + 1), key=lambda x: f[m][x])
    starts = {}
    for j in range(m, 0, -1):
        pk, t = back[j][k]
        if t is not None:
            starts[cands[j - 1][0]] = (order[t], cands[j - 1][3])
        k = pk
    out, cur = {}, None
    for i, l in enumerate(lines):
        if i in starts:
            cur, content = starts[i]
            out[cur] = content
        elif cur is not None:
            out[cur] = (out[cur] + " " + l).strip()
    return out
