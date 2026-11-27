# Evaluation on the GMe Ins-1 dataset

Run: `python tests/evaluate.py --fonts tests/fonts --papers 10` (seed 7).

## 1. Dataset ingestion
| | |
|---|---|
| Papers (question + solution + descriptor) | 57 (classes 1–8, 11 subjects) |
| Questions | 1,790 |
| Question text extracted (OCR) | 1,438 (80%) |
| Written answers extracted from solution PDFs | 1,391 (78%) |
| MCQ keys (from descriptor sheets) | 689 |
| MCQ question/key alignment check (keyed option text = solution text) | 251 / 314 (80%; most misses are OCR differences such as ₹ vs %) |
| Questions usable in text-only generated papers | 1,105 |

Weak spots: Hindi question papers OCR poorly (Devanagari + decorative layout), so few Hindi questions are usable for generated papers;
figure-based questions are excluded from generation.

## 2. Answer generator
| Check | Result |
|---|---|
| Generated papers (all classes × subjects × 3 seeds) | 174 papers, 3320 questions |
| Questions with a model answer | 3320 / 3320 (100%) |
| Questions with a marking rubric | 3308 / 3320 |
| Rule solver on dataset maths MCQs it recognises (key hidden) | 5 / 5 |
| Leave-one-out (key hidden, answered from *other* solved questions) | answered 427 / 1105, correct 397 (93% precision) |

Without an LLM the engine only answers *new, unseen* questions when the solver recognises them or a near-identical solved question exists;
set `ANTHROPIC_API_KEY` to cover the rest.

## 3. Handwritten answer checking
No real handwritten answer sheets are in the dataset, so sheets were synthesised: simulated strong / average / weak students
(92% / 65% / 35% correct, some blanks, wrong options, wrong numbers, wrong text), written in 8 handwriting fonts
(incl. Devanagari), on ruled paper, photographed look (rotation ±2.5°, perspective, uneven light, noise, blur, JPEG).
Offline Tesseract reader.

| Metric | Result |
|---|---|
| Sheets / pages / questions | 57 / 97 / 1269 |
| Marking logic on the true (typed) answers vs ground truth | **98%** |
| Answers located on the sheet | 68% |
| Question marks identical to marking the true answers | 64% |
| … neat print-style handwriting (Patrick Hand, Gochi Hand, Caveat) | 83% |
| … messy / decorative styles (Shadows Into Light, Rock Salt) | 38% |
| … Hindi (Devanagari) | 40% |
| Mean absolute error of sheet total | 10.88 marks (of ~34) |
| OCR time | 2.06 s / page |

Per font: patrick-hand-latin 87%, gochi-hand-latin 86%, caveat-latin 77%, kalam-latin 65%, indie-flower-latin 60%, rock-salt-latin 44%, kalam-devanagari 40%, shadows-into-light-latin 32%

**Reading the result:** the marking logic is sound (98% on correctly read answers); the bottleneck is offline OCR of handwriting.
With neat print-style writing about 5 in 6 questions get the same mark as a teacher would; messy writing and Hindi are not reliable
with Tesseract. For real classroom sheets use the Claude vision reader (`ANTHROPIC_API_KEY`), which is built for handwriting and Hindi,
and keep teacher review of partial/long answers. These numbers come from synthetic sheets; validate on 20–30 real scanned sheets before relying on them.
