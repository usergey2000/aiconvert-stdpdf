# CHANGELOG

## 2026-12-15 — Raster input: extracted text + non-text graphics (final)

`convert.py` accepts image inputs (e.g. `history5grade-page-00X.png`, scanned
textbook pages). Each image becomes a one-page standard PDF containing **only
extracted text and non-text images**, in the same style and layout as the scan:

- **Text** — tesseract OCR (`tesserocr`, `rus+eng`; conf ≥ 40, dotted-leader
  tokens kept). Every word is then *re-rendered* as native text with its
  original position/size recovered from the scan's actual ink geometry
  (not the padded OCR box):
  - font family + weight + slant by template matching the word against
    rendered candidates (Liberation Serif/Sans × Regular/Bold/Italic/BoldItalic,
    IoU on normalized masks) — recovers serif body, bold headings, italics,
    sans display titles
  - size = scan ink height (line-median for consistency), capped by scan ink
    width so rendered words never overflow their original footprint
  - color sampled from high-contrast scan pixels with local-background
    subtraction — white titles on the red banner, crimson display text and
    teal headings all come out in their original colors
- **Non-text graphics** — ink regions not covered by word boxes are
  component-labeled, proximity-merged, and embedded at full resolution as
  image crops (banner, QR code, logos); OCR'd word regions are inpainted
  (local background) out of the crops, so text lives only in the text layer
- Unicode-safe embedding (Liberation TTFs); base-14 Helvetica on the PDF path
- e-mail addresses masked to `<e-mail>` in both the text layer and the
  text by-product (anonymity rule); the scan's printed book content is the
  source material and is preserved verbatim
- OCR dependency: `tesserocr` + tesseract data (`eng`, `rus`) — looked up in
  `$TESSDATA_PREFIX`, `./tessdata`, `~/.local/share/tessdata`,
  `/usr/share/tessdata`; graceful image-only fallback if absent
- `.gitignore`: added `tessdata/`

**Known limitations** (OCR-bound, not pipeline bugs): ~150 dpi scans produce
isolated Cyrillic misrecognitions (и/ш, е/в) and a few wrong digits
(2023→2028); the TOC page (`…-004`) loses a handful of words whose
dotted-leader lines confuse tesseract, and a few low-confidence tokens
("RTE", "a") render as-is.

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
