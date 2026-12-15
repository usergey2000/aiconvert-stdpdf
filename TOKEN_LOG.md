# Token & Activity Log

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
