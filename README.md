# Test Paper Generator (Class 1–8 GMe + Class 12) with Answer Generator and Handwritten Answer Checking

Run:
    sudo apt install tesseract-ocr tesseract-ocr-hin poppler-utils   # OCR + PDF pages (Windows: install Tesseract and Poppler, add to PATH)
    pip install -r requirements.txt
    python app.py        # open http://127.0.0.1:5000

Every click on **Generate** builds a different paper (random seed). The seed is embedded in the page, so
"Download PDF" gives exactly the paper you see; "New paper, same settings" makes another one.

Subjects: Physics, Chemistry, Biology, Mathematics, Computer Science, Economics, Accountancy, English, Hindi.

## Where the questions come from
1. `data/bank/*.json`  – questions transcribed from the real CBSE 2024/2025 papers (Set 1; figure-based questions skipped).
2. `data/gen/*.json`   – new original questions (Physics 48, Chemistry 60, Biology 50, Hindi 44) written in board style.
3. `generators.py`     – ~60 templates that draw fresh numbers/code/data every time and compute the answer in code
                         (Physics, Chemistry, Biology, Maths, Computer Science, Economics, Accountancy).
4. `extra_bank.py`     – concept questions for Economics, Accountancy and English grammar/writing.

To add more questions, drop a JSON list in `data/gen/` (same fields as the existing files) and restart.
Hindi papers: use "Print / Save as PDF" (the PDF library cannot shape Devanagari).

## Login (students and teachers)
- Open http://127.0.0.1:5000 – you are sent to the login page.
- **Students** click "Create an account" and register as Student.
- **Teachers** register as Teacher and enter the **teacher code**. The code is printed in the terminal when the app
  starts and saved in `data/teacher_code.txt`. Share it only with teachers.
- Teachers can include the answer key in papers and use **Manage users** (reset a password, delete an account,
  generate a new teacher code). Students can generate and download papers but never see the answer key.
- Accounts are stored in `data/users.db` (passwords are hashed). Delete that file to reset all accounts.
- Passwords need at least 8 characters; 5 wrong logins lock that username for 5 minutes.
- This is meant for one PC or a school network. For public internet use, run it behind HTTPS with a production server.


## New: Class 1–8 papers from the GMe dataset
`data/gme/*.json` holds 1,790 questions from 57 GMe Ins-1 papers (Maths, English, English Lit, Hindi, Hindi Lit, EVS,
Computer, Physics, Biology, Geography, History & Civics). Pick a class (1–8 or 12) on the home page.
Each question keeps its class, paper, Q.No., topic, sub-topic, descriptor, marks, answer key and explanation.
MCQ keys come from the descriptor sheets; written answers come from the solution PDFs (OCR).
Figure-based questions (abacus, colouring, maps, ...) are kept for checking original papers but are not used in generated papers.

Rebuild the bank from the original zips (only needed if the dataset changes):
    python tools/manifest.py <folder with unzipped dataset>    # writes manifest.json
    python tools/ocr_all.py                                     # OCR every Que/Sol PDF (cached)
    python tools/ingest.py data/gme

## New: answer generator (`answer_engine.py`)
Every question in a generated paper now gets a model answer, explanation and marking rubric (key points + keywords):
1. answer key already attached (CBSE bank, GMe solutions, computed templates)
2. rule-based solver (BODMAS, profit/loss, %, unitary method, Roman numerals, number names, LCM/HCF, place value ...)
3. most similar solved question in the bank (TF-IDF)
4. optional LLM: set `ANTHROPIC_API_KEY` to answer anything else
Teachers can also type any question at **/answer**.

## New: handwritten answer checking (`handwriting.py`, `grader.py`)
On a generated paper (or for an original GMe paper on the home page) upload photos / scans / a PDF of the answer sheet.
The sheet is deskewed, shadows and ruled lines are removed, every text line is OCR'd, answers are matched to question
numbers (dynamic-programming alignment, tolerant of misread numbers), then marked:
MCQ by option letter or option text, numeric answers by value, short answers by fuzzy match,
long answers by key-point / keyword coverage with partial marks (half-mark steps). Teachers see the model answer per question.
**Ask students to start each answer on a new line with its question number ("1. B", "14) vein").**

OCR readers: `tesseract` (offline, default) or `claude` (vision model, far better for cursive and Hindi handwriting;
used automatically when `ANTHROPIC_API_KEY` is set). Treat automatic marks as a first pass and review partial answers.

## Tests
    python tests/test_app.py tests/fonts/patrick-hand-latin-400-normal.ttf     # end-to-end: login, generate, check sheet, answer tool
    python tests/evaluate.py --fonts tests/fonts --papers 10   (fonts: OFL handwriting fonts)
Results of the last run are in `tests/EVALUATION.md`.

## Deploy on Render
The repo includes a `Dockerfile` (installs Tesseract + Hindi + Poppler, runs gunicorn) and a `render.yaml` blueprint.
1. Push this folder to a GitHub repository.
2. Render dashboard → **New + → Blueprint** → choose the repo → Apply.
   (Or **New + → Web Service** → repo → Language **Docker**.)
3. Environment variables: `TEACHER_CODE` (the code teachers type when registering), `SECRET_KEY` (auto-generated by the blueprint),
   `DATA_DIR=/var/data` with a 1 GB disk mounted at `/var/data` so accounts survive redeploys (paid instance),
   optional `ANTHROPIC_API_KEY`.
Free plan: works, but sleeps after 15 min idle (first request takes ~1 min) and has no disk, so accounts are wiped on each deploy.
