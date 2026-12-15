# Token & Activity Log

## 2026-12-15 16:05 CST — executable CLI (-o / --html / --dpi) + README

- **Model:** orcarouter/Qwen3.8-27B-Uncensored
- **Task:** per user requests — (a) create a detailed README.md (description,
  dependencies, installation, run options, examples); (b) make `convert.py`
  executable; accept input files from the command line; add an option to
  create HTML output; allow specifying the output file.
- **Files modified:** `convert.py` (argparse CLI; `-o/--output` with .pdf/.html
  primary-format selection; `--html` self-contained HTML renderer —
  `write_html_document`, `pdf_to_html_pages`, `_b64_png`, `_css_color`,
  `_font_css`; `convert()`/`convert_image()` gain `html_path` /
  `dpi_override`; per-input error isolation; `analyze_word` returns
  `ascent_frac` for HTML span placement); `README.md` (new);
  `CHANGELOG.md` (new section); `output/history5grade-page-002.html`
  (fresh render, tracked).
- **Approximate size:** medium-large session (CLI + HTML pipeline + README +
  re-testing). Exact token counts not captured (not read from CLI JSON / `/cost`).
- **Verification:** `./convert.py --help` clean; CLI-input + `-o /tmp/x.pdf`
  OK; `-o /tmp/x.html` OK (PDF written next to it); `--html` on page 002 OK;
  HTML inspected — positioned styled spans (serif/sans, bold/italic, original
  colors), embedded base64 graphics, no raw e-mails (masked); `py_compile` OK.
- **Follow-up steps:** commit (code+docs, then fresh renders) and retag/push
  `v01-00-00` per the established repo workflow.

## 2026-12-15 14:38 CST — leader-aware OCR pass (dotted-leader / TOC lines)

- **Model:** orcarouter/Qwen3.8-27B-Uncensored
- **Task:** per user request, fix TOC (004) OCR where dotted leaders garble
  tesseract (dropped words, "Глава 1…" → "1. RTE", missing page numbers).
- **Files modified:** `convert.py` (`ocr_words` rewritten — row-profile line
  bands, column-profile leader detection via `_dot_level`/`_title_end`,
  title/number crop split in `_line_words`, digits-only-whitelist number read,
  dash + `§`-marker normalization; removed obsolete `_find_leader_run`,
  `_merge_boxes`, `detect_leader_mask`); `CHANGELOG.md` (new section);
  re-rendered all three `output/` pages.
- **Approach:** iterated several leader-detection variants (tesseract boxes +
  merge; blank-leader whole-page; row-profile bands) and settled on row-profile
  bands + column-profile leader + isolated title/number crops, which is clean
  for the TOC and leaves dense justified text (003) on tesseract's reading
  order. Number reads use a digits-only whitelist (PSM 7, small pad) — single
  digits and 2-digit numbers now extract reliably; non-digit marks in the
  number column become `—`.
- **Approximate size:** large session — many measure/OCR/verify iterations on
  the TOC scan plus re-verification of 002/003. Exact token counts not
  captured (not read from CLI JSON / `/cost`).
- **Verification:** TOC (004) now all 31 lines with clean titles, correct page
  numbers (6…96) and the four `—` sections; 0 graphics (leader dots no longer
  misclassified); cover (002) and copyright (003) re-rendered and visually
  confirmed — no regression, e-mails masked (`<e-mail>`); `pdftotext`/PyMuPDF
  extraction clean.
- **Follow-up steps:** housekeeping (commits + retag) this step. Remaining
  TOC OCR quirks are tesseract-bound (isolated `3`→`8`, `В`→`Bo`, `Г`→`` ` ``);
  none affect the leader/number structure.

## 2026-12-15 04:20 CST — raster pipeline rework: extracted text + non-text graphics

- **Model:** orcarouter/Qwen3.8-27B-Uncensored
- **Task:** per user spec, output PDFs must contain **only extracted text and
  non-text images**, same style/layout as the scans (replaces the earlier
  "full scan + invisible text layer" approach). Review + rework + re-verify.
- **Files modified:** `convert.py` (image path rewritten: per-word template
  style matching vs Liberation Serif/Sans × reg/bold/italic, scan-ink
  geometry for position/size, local-bg color sampling, line-median sizing
  with width cap, graphic crops with OCR'd text inpainted out);
  `CHANGELOG.md` (raster section rewritten); re-rendered all `output/`.
- **Approximate size:** large session — many render/measure/fix iterations on
  the 3 textbook scans. Exact token counts not captured (not read from CLI
  JSON / `/cost`).
- **Verification:** cover (002): banner + white title + crimson titles + all
  body text correct, no doubled glyphs; copyright page (003): full text with
  correct bold/italic/serif, QR code as graphic, e-mail masked in text layer;
  TOC (004): structure/numbers/teal headings OK — OCR-limited word drops on
  dotted-leader lines (documented in CHANGELOG); metis PDF path unchanged and
  re-verified; `pdftotext` + PyMuPDF extraction clean; no e-mails in any
  output.
- **Follow-up steps:** none blocking. Possible later: TOC OCR improvement
  (leader-aware pass), higher-dpi source scans for better OCR accuracy.

## 2026-12-15 02:35 CST — test pipeline on input/*.png + publish repo

- **Model:** orcarouter/Qwen3.8-27B-Uncensored
- **Task:** (a) extend `convert.py` to convert scanned-page images (PNG) into
  standard PDFs with an OCR text layer; (b) test on `input/history5grade-page-002/003/004.png`;
  (c) create public repo, tag `v01-00-00`, push.
- **Files modified / produced:**
  - `convert.py` (raster input path, OCR via tesserocr rus+eng, Unicode-safe
    font selection, e-mail masking, line-based text layer)
  - `output/history5grade-page-002.pdf` + `_text.txt`
  - `output/history5grade-page-003.pdf` + `_text.txt`
  - `output/history5grade-page-004.pdf` + `_text.txt`
  - `CHANGELOG.md`, `.gitignore` (tessdata/)
- **Environment setup (user level, outside repo):** `pip install --user
  tesserocr`; downloaded tesseract data `eng.traineddata`, `rus.traineddata` to
  `~/.local/share/tessdata/`.
- **Approximate size:** moderate session (several iterations of OCR debugging +
  verification renders). Exact token counts not captured (not read from CLI
  JSON / `/cost`).
- **Verification:** converted pages visually identical to the scans; Cyrillic
  text extracts correctly in PyMuPDF and poppler `pdftotext`; e-mails masked in
  text layer + by-products (`<e-mail>`); no real logins/usernames committed.
- **Follow-up steps:** none blocking. Repo name `aiconvert` was already taken
  by an older, different project on the account — new public repo created under
  a distinct name (see final report / `git remote -v`).

## 2026-12-15 01:49 CST — convert input/*.pdf via CLAUDE.md

- **Model:** orcarouter/Qwen3.8-27B-Uncensored
- **Task:** Convert `input/*.pdf` into standard PDFs (extracted native text +
  images, layout preserved) per the project overview in `CLAUDE.md`.
- **Files modified / produced:**
  - `convert.py` (existing pipeline — re-run, no code change this session)
  - `output/metislayoutandspecification.pdf` (2 pages, regenerated)
  - `output/metislayoutandspecification_text.txt` (text by-product, regenerated)
  - `.gitignore` (created — test/log folders, per Development Rules)
- **Approximate size:** small task; single ~158-line script re-run plus
  validation reads. Exact token counts not captured (not read from CLI JSON /
  `/cost`), so none are recorded here.
- **Verification performed:** text is native/selectable (`pdftotext`); fonts are
  standard non-embedded base-14 Helvetica; both rack-table raster images
  re-embedded at original geometry; both pages visually match the originals
  (only sub-pixel font-rendering differences); no e-mails in output (anonymity
  rule satisfied).
- **Follow-up steps (none blocking):**
  - Not yet a git repository — no commits made (CLAUDE.md: deployment/commits
    are the user's action). Initialize the repo and commit when the user wants.
  - `CLAUDE.md` "Key Architecture", "Commands" and "Log filenames" sections are
    still thin/template — could be filled in if the user wants them completed.
