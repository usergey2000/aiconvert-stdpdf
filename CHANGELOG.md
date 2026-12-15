# CHANGELOG

## 2026-12-15 — Raster (scanned page) input: PNG/JPG/TIFF → standard PDF

- `convert.py` now accepts image inputs (e.g. `history5grade-page-00X.png`,
  scanned textbook pages). Each image becomes a one-page standard PDF:
  - scan embedded at full resolution, page sized from image DPI (metadata, or
    150 dpi default for typical scans)
  - invisible OCR text layer (tesseract via `tesserocr`, `rus+eng`; conf ≥ 40),
    one text object per OCR line with a shared baseline so any viewer
    rebuilds whole lines
  - Unicode-safe fonts: base-14 Helvetica for cp1252 text, embedded
    Liberation Sans (Helvetica metrics) for Cyrillic/other non-Latin — fixes
    Cyrillic extraction (base-14 WinAnsi cannot encode it)
  - e-mail addresses masked to `<e-mail>` in the text layer and text by-product
    (CLAUDE.md anonymity rule); the scan image itself keeps the book's printed
    content verbatim (it is the source material, layout must be preserved)
- OCR dependency: `tesserocr` + tesseract data (`eng`, `rus`) — looked up in
  `$TESSDATA_PREFIX`, `./tessdata`, `~/.local/share/tessdata`,
  `/usr/share/tessdata`; graceful image-only fallback if absent.
- Tested on `input/history5grade-page-002/003/004.png` (cover, copyright and
  first content page of a Russian history textbook): output visually identical
  to the scans, Cyrillic text selectable in both PyMuPDF and poppler (`pdftotext`).
- `.gitignore`: added `tessdata/`.

## 2026-12-15 — PDF conversion pipeline (initial)

- Added `convert.py`: converts each PDF in `input/` into a **standard PDF** in
  `output/` with extracted, native (selectable) text and images, preserving the
  original layout (page size, positions, sizes, colors, bold/italic).
  - Rebuilds each page in z-order: vector decorations (rules, arrows) →
    re-embedded raster images (rack-layout tables) → text re-rendered with
    base-14 fonts (Helvetica, non-embedded) for a portable, compact standard PDF.
  - Also emits a plain-text by-product `output/<name>_text.txt`.
  - Usage: `python3 convert.py [PDF ...]` (default: `input/*.pdf`).
- Converted `input/metislayoutandspecification.pdf` (2 pages) →
  `output/metislayoutandspecification.pdf` (2 pages, 75.4 KB) + text by-product.
- Verification: output text is native/selectable (`pdftotext`), fonts are
  standard non-embedded Helvetica, both rack-table images re-embedded at
  original geometry; rendered pages visually match the originals (residual
  pixel differences are sub-pixel font-glyph rendering from the base-14
  substitution, no positional drift).

## Notes

- `output/` holds generated reports; keep anonymized (no real logins, usernames,
  real names, or e-mails).
- Log/test folders are gitignored and never committed.
