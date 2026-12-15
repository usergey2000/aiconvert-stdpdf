# CHANGELOG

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
