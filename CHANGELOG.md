# CHANGELOG

## 2026-12-15 — Executable CLI, `-o` output file, `--html` output, README

- `convert.py` is now an **executable** (`chmod +x`, shebang) and takes a real
  argument parser (`./convert.py --help`):
  - **input files from the command line**: `./convert.py FILE [FILE ...]`
    (default unchanged: `input/*.pdf` + image files in `input/`)
  - **`-o, --output FILE`** — output file for a single input; the extension
    selects the primary format (`.pdf` or `.html`); the `_text.txt`
    by-product is written next to it
  - **`--html`** — also writes a **self-contained `.html`** rendering of each
    input: text as absolutely-positioned styled spans (original family/
    weight/slant/size/color, Liberation fallback stacks), non-text graphics as
    embedded base64 images — no external assets; e-mails masked in the HTML too
  - **`--dpi N`** — override the assumed scan DPI (default 150)
  - per-input error isolation (one bad file no longer aborts the batch)
- **README.md** added: project description, how the PDF and scan paths work,
  dependencies (PyMuPDF, Pillow, numpy, tesserocr + tessdata `eng`/`rus`,
  Liberation fonts), installation steps (pip, tessdata download, fonts), full
  CLI reference with examples, project layout and known limitations.

## 2026-12-15 — Leader-aware OCR pass (dotted-leader / TOC lines)

Dotted TOC leaders (`. . .` between a title and its page number) corrupted
tesseract's whole-line read: garbled titles ("Глава 1. Счёт лет в истории" →
"1. RTE"), dropped words, and missing page numbers. `ocr_words()` is now
leader-aware:

- **Line bands from the ink row profile** (`_row_bands`) — clean, non-duplicating
  single visual lines (tesseract's level-4 boxes fragment/duplicate TOC lines).
- **Leader detection from the column profile** (`_dot_level`, `_title_end`):
  an adaptive per-line threshold separates short dot marks from tall
  letters/digits; the first wide gap (≥ 4 % of page width) after the title marks
  the dotted leader, so the title ends just before it.
- **Title / number split** (`_line_words`): when a leader is present the title
  and the page number are OCR'd as isolated crops — far cleaner than the dotted
  line as a whole. The number is read with a **digits-only whitelist** (PSM 7,
  small pad); a short mark in the number column with no digits is a **dash**
  (a section that shares its chapter's page, e.g. `§1. … —`).
- **No-leader lines keep tesseract's words in their original reading order**, so
  dense justified pages (e.g. the copyright page) are unaffected.
- **§-marker normalization**: tesseract often misreads the `§` glyph as `5`/`S`/
  `$`/`;` a line's leading `<that><digits>.` is restored to `§<digits>.`
- Leader dots are returned as a mask so they are no longer misclassified as
  non-text graphics (TOC page now renders **0** graphics).

**Result:** the TOC (`…-004`) now extracts all 31 lines with clean titles,
correct page numbers (6…96) and the four `—` sections; no doubled glyphs, no
dot-leader graphics. Cover (002) and copyright (003) re-verified — no
regression, e-mails still masked.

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
