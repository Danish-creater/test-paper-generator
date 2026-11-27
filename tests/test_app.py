"""End-to-end smoke test of the web app: register, generate, answer key, check a handwritten sheet.

    python tests/test_app.py /path/to/handwriting-font.ttf
"""
import io
import os
import random
import re
import sys
import tempfile

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
import app as A          # noqa: E402
import evaluate as E     # noqa: E402

FONT = sys.argv[1]


def token(html):
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def main():
    A.app.config["TESTING"] = True
    c = A.app.test_client()
    code = open(os.path.join(ROOT, "data", "teacher_code.txt")).read().strip()
    user = f"t{random.randrange(10**6)}"
    t = token(c.get("/register").get_data(as_text=True))
    r = c.post("/register", data=dict(csrf_token=t, role="teacher", name="Test Teacher", username=user,
                                      password="password123", confirm="password123", code=code))
    assert r.status_code in (200, 302), r.status_code
    t = token(c.get("/login").get_data(as_text=True))
    r = c.post("/login", data=dict(csrf_token=t, username=user, password="password123"), follow_redirects=True)
    html = r.get_data(as_text=True)
    assert "Choose class and subject" in html, "login failed"
    t = token(html)

    form = dict(csrf_token=t, cls="5", subject="Mathematics", board="CBSE", difficulty="Mixed", marks="30",
                duration="1 Hour", topic="", mcq="on", short="on", long="on", case="on", answers="on", seed="4242")
    r = c.post("/generate", data=form)
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "Answer key" in html and "Check the handwritten answers" in html
    print("generate: OK  (class 5 maths paper with answer key + upload form)")

    paper = A.generate_paper("Mathematics", "CBSE", "Mixed", 30, "1 Hour", "", A.ALL_TYPES, True, 4242, 5)
    rng = random.Random(1)
    ans, _ = E.student_answers(paper["questions"], 0.9, rng)
    pages = E.render_sheet(ans, FONT, rng)
    ok, buf = cv2.imencode(".jpg", pages[0])
    data = dict(form, sheet=(io.BytesIO(buf.tobytes()), "sheet.jpg"), backend="tesseract")
    r = c.post("/check", data=data, content_type="multipart/form-data")
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "ANSWER SHEET CHECKED" in html, html[:500]
    print("check generated paper:", re.search(r"<h1>(.*?)</h1>", html).group(1), "marks")

    pid = "GMe-C6-Phy"
    qs = [dict(q, no=q["qno"]) for q in sorted(A.GME_PAPERS[pid], key=lambda x: x["qno"]) if q.get("answer") and not q.get("has_diagram")]
    ans, _ = E.student_answers(qs, 0.9, rng)
    pages = E.render_sheet(ans, FONT, rng)
    with tempfile.TemporaryDirectory() as td:
        from PIL import Image
        ims = [Image.fromarray(p[:, :, ::-1]) for p in pages]
        pdf = os.path.join(td, "s.pdf")
        ims[0].save(pdf, save_all=True, append_images=ims[1:])
        r = c.post("/check-original", data=dict(csrf_token=t, paper_id=pid, backend="tesseract",
                                                 sheet=(open(pdf, "rb"), "sheet.pdf")), content_type="multipart/form-data")
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "ANSWER SHEET CHECKED" in html
    print("check original dataset paper (PDF upload):", re.search(r"<h1>(.*?)</h1>", html).group(1), "marks")

    r = c.post("/answer", data=dict(csrf_token=t, question="A factory produces 360 machines in 30 days. How many machines does it produce in 20 days?", options="", marks="2"))
    html = r.get_data(as_text=True)
    assert "240" in html, "answer generator failed"
    print("answer generator: OK (unitary method -> 240)")
    r = c.post("/answer", data=dict(csrf_token=t, question="Write the Roman numeral for 489.", options="", marks="1"))
    assert "CDLXXXIX" in r.get_data(as_text=True)
    print("answer generator: OK (Roman numeral 489 -> CDLXXXIX)")
    print("ALL APP TESTS PASSED")


if __name__ == "__main__":
    main()
