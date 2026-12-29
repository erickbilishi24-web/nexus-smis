# The pattern-learning engine

Goal: upload a curriculum design you have never shown the module (any grade PP1-12, any learning area, text PDF or scanned PDF) and get
the same teaching documents - without anyone writing a new parser.

## What it learns, and what it does not
It learns **layout and wording of headers/cells**, never curriculum content.

| Layer | Model | Learns from | Decides |
|---|---|---|---|
| Header model | char n-gram TF-IDF + logistic regression | header wordings (English, Kiswahili, ...) | which column is Strand / Sub-strand / Outcomes / Experiences / Inquiry questions / Lessons / ignore |
| Content model | word + shape features + logistic regression | cells of designs it has already read | which field a cell is when columns are merged, shifted, empty or OCR'd (monotone alignment of cells to the schema) |
| Layout memory | fingerprint file | every layout met | "new layout" warning the first time a design is shaped differently |
| Family model | TF-IDF + logistic regression | learning-area names and the verbs of outcomes/experiences | which teaching moves suit the subject (numeric, language, arts, physical, inquiry, values) |

Everything extracted is original wording; nothing is generated. Anything uncertain becomes a review flag (low confidence, OCR used, new layout, repeated codes, renumbered outcome letters).

## Pipeline for one design
1. `reader` - text-layer pages: ruled tables. Scanned pages: tesseract OCR (300 dpi, cached) and the words are projected onto columns found by the header model.
2. `assemble` - header detection (1 or 2 header rows), column roles, per-row cell-to-field alignment, sub-strand grouping, lesson-count cues (`(8 lessons)`, `4 lessons`, `Vipindi 3`), competencies / values / PCIs / links kept with their sub-strand, fragment filter, unique codes.
3. `engine.parse_any` - also runs the original KICD rules parser; keeps whichever scores higher (every sub-strand needs lessons + outcomes + experiences). The result carries `confidence`, `parser`, flags.
4. The normal module takes over: ingestion report -> teachable units (= official lesson count) -> scheme of work, lesson plans, assignment, assessment, record of work, journal.

## Training
```
# bootstrap / retrain on a folder or zips of designs (self-labelling, 2 rounds, cross-validated, logged)
python -m nexus_cbc.learn.train corpus GRADE_1.zip GRADE_2.zip ...

# teach something it got wrong or has never seen (a language, a new header wording, a lesson word)
python -m nexus_cbc.learn.train correct corrections.json
#   {"headers": [["Mada Ndogo","substrand"]], "cells": [["By the end of ...","slo"]], "lesson_words": ["vipindi"]}

python -m nexus_cbc.learn.train report
```
Models live in `nexus_cbc/learn/models/` (override with `NEXUS_MODEL_DIR`); `training_log.json` records every round with its cross-validation score.
Adding a new design family = run `corpus` on a folder containing it. Fixing a mistake = one line in `corrections.json`.

`training/kiswahili_teaching.json` is a worked example: before it, a Kiswahili design yields nothing (the engine refuses to guess); after it, the same file is read correctly.

## Honest limits
- Scanned designs depend on OCR quality: names and counts can be damaged ("Handwriti"). They are always flagged `ocr_used`; verify the review list once per scanned design.
- Layouts built as pictures of tables with no header row, or books that mix several learning areas in one PDF, need a first teaching round.
- The models learn layouts from the designs supplied so far (Grades 1-5 and 7 here). Designs for PP1-PP2 and Grades 6-12 will often work; the first one in a new shape will be flagged "new layout".
- Lesson-plan wording is still template-driven (family-specific) or LLM-written when an API key is set; it is not learned from teachers' own plans. If you give me sample plans per subject, that is the next thing to train.

## Trained on (v0.4)
PP1, PP2 and Grades 1-11: 165 curriculum designs (text and scanned). Final training round: 62,964 cell examples (cross-validation 0.975) and 29,850 header examples (0.999).
Evaluation of every design with the shipped models: 155 of the PDFs read without error; about half read completely (every sub-strand has lessons, outcomes and experiences, confidence >= 0.9).

### Designs that state no lesson count
Senior School (Grade 10-11) designs and several language designs (French, Arabic, German, some Kiswahili) give no lessons per sub-strand. The engine never guesses one.
Those sub-strands stop with "set the lesson count first". A curriculum admin then either sets one (`POST /api/curriculum/<doc>/lessons {"sub_strand_id":n,"lessons":k}`)
or spreads the lessons of the year over them (`{"distribute_total": N}`, proportional to outcomes + experiences). Both are logged as review flags (`lessons_set_by_user`).

### Known weak spots (flagged, not hidden)
- Grade 4 Physical Health Education: block layout, reads 0 sub-strands - needs one `train correct` round.
- Kiswahili designs: headers are understood, but the "(Vipindi n)" counts sit in a column the reader does not link to the sub-strand; most counts come out empty (set by admin) and the sub-strand count can be over-read.
- Scanned Grade 11 designs and Grade 1-3 English/Indigenous: OCR text is noisy; always review.

## Display rules (client-mandated)
- Scheme of Work: the strand is printed on every row; outcomes are labelled a), b), c).
- Lesson Plan (both layouts): the three outcomes are labelled a), b), c).
