# aiconvert

Convert **PDFs and scanned-page images** into clean, standard PDFs (and
optionally self-contained HTML pages) that contain **only the extracted text
and the non-text graphics**, in the **same style and layout** as the
original — native, selectable text with the original fonts, weights, slants,
sizes, colors and positions, and full-resolution crops of banners, QR codes,
logos and other artwork.

Typical input: scans of textbook pages (PNG/JPG/TIFF) or a PDF that contains
such graphic pages.

```
input/history5grade-page-004.png   (a table of contents scan)
        │
        ▼  ./convert.py
output/history5grade-page-004.pdf  (native text, selectable, same layout)
output/history5grade-page-004_text.txt  (plain-text by-product, e-mails masked)
output/history5grade-page-004.html      (optional --html, self-contained)
```

## What it does

### PDF input
Every page is rebuilt in a new document, in z-order:

1. vector decorations (rules, arrows, rectangles) — redrawn as paths;
2. embedded raster images (e.g. rack-layout tables) — re-embedded at their
   original position and size;
3. text — re-rendered as **native, selectable text** with its original
   size, color and position (standard base-14 fonts for ASCII, embedded
   Liberation fonts for Cyrillic/Unicode).

### Image (scan) input
Each image becomes a one-page standard PDF containing **only** extracted text
and non-text graphics:

1. background differencing (Gaussian-blur estimate) yields an **ink mask**
   that drives both OCR and graphics detection — works for dark-on-light,
   light-on-dark and colored-on-white pages;
2. OCR via **tesseract** (`tesserocr`, `rus+eng`); every word is then
   **style-matched** by template correlation against rendered candidates
   (Liberation Serif/Sans × Regular/Bold/Italic/BoldItalic) — recovering font
   family, weight, slant and size **from the scan itself**;
3. word **color** is sampled from the scan (local background vs glyphs) —
   white titles on a red banner come out white;
4. **leader-aware OCR** for dotted TOC lines: the leader (`. . .`) between a
   title and its page number is detected from the ink column profile, and the
   title and the number are OCR'd as isolated crops (the number with a
   digits-only whitelist). Dotted leaders are exactly what garbles
   tesseract's whole-line read — this pass removes the garbling, recovers
   page numbers, and turns "no digit, just a mark" into a `—` (a section that
   shares its chapter's page);
5. **non-text graphics** (banner, QR code, logos) are cropped from the
   original at full resolution and placed at their original positions; the
   OCR'd word regions are inpainted out of the crops so text lives only in
   the text layer (no doubled glyphs);
6. a plain-text extraction is written as a by-product, with **e-mail
   addresses masked** to `<e-mail>` (anonymity rule).

## Dependencies

- **Python 3.9+** (tested on 3.13)
- **PyMuPDF** (`pymupdf`) — PDF building and rendering
- **Pillow** — image processing
- **numpy** — masks and profiles
- **tesserocr** + **tesseract language data** (`eng`, `rus`) — OCR for image
  input only; the pipeline degrades gracefully to a graphics-only PDF when
  tesseract data is absent
- **Liberation fonts** (`liberation-serif`, `liberation-sans`) — used for
  style matching, text embedding and HTML rendering

## Installation

```bash
# 1. clone
git clone git@github.com:usergey2000/aiconvert-stdpdf.git
cd aiconvert-stdpdf

# 2. Python packages
python3 -m pip install --user pymupdf pillow numpy tesserocr
#   (or, in a venv:  python3 -m venv .venv && . .venv/bin/activate
#                     pip install pymupdf pillow numpy tesserocr)

# 3. tesseract language data (eng + rus) — looked up in this order:
#    $TESSDATA_PREFIX, ./tessdata, ~/.local/share/tessdata, /usr/share/tessdata
mkdir -p ~/.local/share/tessdata
cd ~/.local/share/tessdata
curl -LO https://github.com/tesseract-ocr/tessdata_fast/raw/main/eng.traineddata
curl -LO https://github.com/tesseract-ocr/tessdata_fast/raw/main/rus.traineddata

# 4. Liberation fonts (Debian/RHEL-family)
sudo dnf install liberation-serif-fonts liberation-sans-fonts   # or:
sudo apt install fonts-liberation
```

Verify: `python3 -c "import pymupdf, PIL, numpy, tesserocr; print('ok')"`.

## Usage

```
./convert.py [OPTIONS] [FILE ...]
```

Run as `./convert.py` (executable) or `python3 convert.py`. With no file
arguments, all `input/*.pdf` plus the image files in `input/` are converted.

### Options

| Option | Description |
|---|---|
| `FILE ...` | Input PDF/image files. Default: `input/*.pdf` and image files in `input/`. |
| `-o, --output FILE` | Output file for a **single** input. The extension selects the primary format: `.pdf` or `.html`. A by-product `_text.txt` is written next to it. |
| `--html` | Also write a **self-contained** `.html` version of each input (text as absolutely-positioned styled spans, graphics as embedded base64 images — no external assets). |
| `--dpi N` | Assumed scan DPI for image input that has no valid DPI metadata (default `150`). Affects the output page size / text scaling. |
| `-h, --help` | Show help. |

### Examples

```bash
# convert everything in input/ (PDFs + scans) -> output/
./convert.py

# convert one scan to PDF (explicit input from the command line)
./convert.py input/history5grade-page-004.png

# several inputs at once
./convert.py input/history5grade-page-002.png input/history5grade-page-004.png

# choose the output file name and location
./convert.py input/history5grade-page-004.png -o /tmp/toc.pdf

# output as HTML (a PDF is still written next to it)
./convert.py input/history5grade-page-004.png -o /tmp/toc.html

# PDF + HTML side by side in output/
./convert.py input/history5grade-page-004.png --html

# a PDF input (2-page spec) to a custom PDF path
./convert.py input/metislayoutandspecification.pdf -o /tmp/spec.pdf

# force the scan DPI assumption (e.g. a 300-dpi scan missing metadata)
./convert.py scan.png --dpi 300
```

### Outputs

Per input file, by default:

| File | Content |
|---|---|
| `output/<name>.pdf` | the standard PDF (native text + non-text graphics, original layout) |
| `output/<name>_text.txt` | plain-text extraction by-product, e-mails masked to `<e-mail>` |
| `output/<name>.html` | self-contained HTML rendering (only with `--html` or `-o x.html`) |

With `-o FILE`, all of the above are written relative to `FILE`'s location.

## Project layout

```
convert.py     the converter (single-file pipeline; executable)
input/         source files (PDFs and scanned pages)
output/        generated PDFs / HTML / text by-products (tracked, anonymized)
CHANGELOG.md   dated change log
TOKEN_LOG.md   session activity log
tessdata/      (gitignored) local tesseract language data, if you put it here
```

## Notes and limitations

- **Anonymity:** committed outputs contain no real logins, usernames, names or
  e-mails; e-mail addresses in the source are masked to `<e-mail>` in every
  output artifact.
- **OCR accuracy** is tesseract-bound: ~150 dpi scans can yield isolated
  Cyrillic misrecognitions (и/ш, е/в) or a few wrong digits. Re-running with a
  higher-resolution source scan improves results; `--dpi` lets you correct a
  wrong DPI assumption.
- **No deployment** is performed by the tool; it only writes the output files.
- HTML output is a faithful layout rendering (positioned spans, not a
  document-flow model); PDF is the primary, print-faithful target.

## License / attribution

Generated commits carry the `Co-Authored-By: Claude Code <noreply@anthropic.com>`
attribution line.
