#!/usr/bin/env python3
"""Convert input PDF(s) and image file(s) into standard PDFs with extracted
text and non-text images, in the same style and layout as the originals.

PDF input — for every page the script rebuilds a clean page in a new
document, in z-order:
  1. vector decorations (lines, arrows, rectangles)  -> redrawn as paths
  2. embedded raster images (e.g. rack layout tables) -> re-embedded at
     their original position and size
  3. text                                            -> re-rendered as native
     (selectable) text, original size/color/position

Image input (PNG/JPG/TIFF scans, e.g. textbook pages) — each image becomes a
one-page standard PDF containing ONLY extracted text and non-text graphics:
  1. background differencing (Gaussian-blur estimate) yields an ink mask,
     which drives both OCR (on a high-contrast enhanced image) and the
     detection of non-text graphics (ink regions not covered by words)
  2. OCR via tesseract (tesserocr, rus+eng); every word is style-matched by
     template correlation against rendered candidates (Liberation Serif/Sans
     x Regular/Bold/Italic/BoldItalic) — recovering font family, weight,
     slant and size from the scan itself
  3. word color is sampled from the scan (local background vs glyphs), so
     e.g. white titles on a red banner come out white
  4. non-text graphics (banners, QR codes, maps, logos) are cropped from the
     original at full resolution and placed at their original positions
  5. plain-text extraction is written as a by-product (e-mails masked)

Outputs, per input file:
  output/<name>.pdf       the standard PDF
  output/<name>_text.txt  plain-text extraction (by-product, e-mails masked)

Usage: ./convert.py [OPTIONS] [FILE ...]
       (default input: input/*.pdf and image files in input/)
       -o, --output FILE   output file for a single input (.pdf or .html)
       --html              also write a self-contained .html version of each
       --dpi N             assumed scan DPI when metadata has none (default 150)

Dependencies: PyMuPDF; for image input also tesserocr + tesseract language
data (eng, rus) — searched in $TESSDATA_PREFIX, ./tessdata,
~/.local/share/tessdata, /usr/share/tessdata.
"""

import argparse
import base64
import html as html_mod
import os
import re
import sys
from pathlib import Path

try:
    import pymupdf as fitz
except ImportError:  # older PyMuPDF
    import fitz  # type: ignore

ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / "output"

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}
OCR_CONF_MIN = 40          # tesseract word confidence threshold
DEFAULT_SCAN_DPI = 150     # assumed dpi when image metadata has none
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
EMAIL_PLACEHOLDER = "<e-mail>"
DOT_WORD_RE = re.compile(r"[.,…'‚`\-—]+")   # dotted leaders etc.

# (family, bold, italic, ttf path, fitz font name)
FONT_CANDIDATES = (
    ("serif", False, False, "/usr/share/fonts/liberation-serif/LiberationSerif-Regular.ttf", "lserif"),
    ("serif", True, False, "/usr/share/fonts/liberation-serif/LiberationSerif-Bold.ttf", "lserifb"),
    ("serif", False, True, "/usr/share/fonts/liberation-serif/LiberationSerif-Italic.ttf", "lserifi"),
    ("serif", True, True, "/usr/share/fonts/liberation-serif/LiberationSerif-BoldItalic.ttf", "lserifbi"),
    ("sans", False, False, "/usr/share/fonts/liberation-sans/LiberationSans-Regular.ttf", "lsans"),
    ("sans", True, False, "/usr/share/fonts/liberation-sans/LiberationSans-Bold.ttf", "lsansb"),
)

_EMBED_REGISTERED = set()


# ---------------------------------------------------------------------------
# shared helpers
# ---------------------------------------------------------------------------

def mask_emails(text):
    """Anonymize e-mail addresses in committed text (CLAUDE.md: never commit
    real logins, usernames, names, e-mails)."""
    return EMAIL_RE.sub(EMAIL_PLACEHOLDER, text)


def cp1252_only(text):
    try:
        text.encode("cp1252")
        return True
    except UnicodeEncodeError:
        return False


def register_embedded_font(page, name, path):
    key = (id(page), name)
    if key not in _EMBED_REGISTERED:
        page.insert_font(fontname=name, fontfile=path)
        _EMBED_REGISTERED.add(key)
    return name


# ---------------------------------------------------------------------------
# PDF input path
# ---------------------------------------------------------------------------

def color_int_to_rgb01(v):
    """PDF integer color (0xRRGGBB) -> (r, g, b) in [0, 1]."""
    return (((v >> 16) & 255) / 255.0, ((v >> 8) & 255) / 255.0, (v & 255) / 255.0)


def map_font(span):
    """Map an arbitrary embedded font to a base-14 font name,
    preserving bold/italic for portable standard PDFs."""
    bold = bool(span.get("flags", 0) & (1 << 4))
    italic = bool(span.get("flags", 0) & (1 << 1))
    if italic:
        return "heit" if bold else "heli"
    return "hebo" if bold else "helv"


def resolve_font(page, text, base_name):
    """Base-14 Helvetica (WinAnsi/cp1252) cannot encode Cyrillic & friends;
    for such text embed a Unicode TTF (Liberation = standard metrics)."""
    if cp1252_only(text):
        return base_name
    for fam, bold, italic, path, name in FONT_CANDIDATES:
        if os.path.isfile(path):
            return register_embedded_font(page, name, path)
    return base_name


def render_drawings(src_page, dst_page):
    """Redraw the page's vector graphics (lines, arrows, rectangles, curves)."""
    for d in src_page.get_drawings():
        items = d.get("items") or []
        if not items or (d.get("stroke") is None and d.get("fill") is None):
            continue  # nothing visible (e.g. clip-only paths)
        stroke = d.get("color")  # PyMuPDF names the stroke color "color"
        fill = d.get("fill")
        width = d.get("width") or 1.0
        extra = {}
        if d.get("fill_opacity") is not None:
            extra["fill_opacity"] = d["fill_opacity"]
        if d.get("stroke_opacity") is not None:
            extra["stroke_opacity"] = d["stroke_opacity"]
        kinds = {item[0] for item in items}
        if kinds == {"l"}:
            points = [items[0][1]]
            points += [item[2] for item in items]
            dst_page.draw_polyline(points, color=stroke, fill=fill,
                                   closePath=True, width=width, **extra)
            continue
        cur = None
        for item in items:
            kind = item[0]
            if kind == "l":
                dst_page.draw_line(item[1], item[2], color=stroke, width=width, **extra)
                cur = item[2]
            elif kind == "re":
                dst_page.draw_rect(fitz.Rect(item[1]), color=stroke, fill=fill,
                                   width=width, **extra)
            elif kind == "qu":
                dst_page.draw_quad(fitz.Quad(item[1]), color=stroke, fill=fill,
                                   width=width, **extra)
            elif kind == "c":
                start = cur if cur is not None else item[1]
                dst_page.draw_bezier(start, item[1], item[2], item[3],
                                     color=stroke, width=width, **extra)
                cur = item[3]


def render_images(doc, src_page, dst_page):
    """Re-embed each raster image at every position it has on the page."""
    for img in src_page.get_images(full=True):
        xref = img[0]
        pix = fitz.Pixmap(doc, xref)
        if pix.alpha or (pix.n - pix.alpha) >= 4:  # drop alpha / CMYK -> RGB
            pix = fitz.Pixmap(fitz.csRGB, pix)
        for rect in src_page.get_image_rects(xref):
            dst_page.insert_image(rect, pixmap=pix)
        pix = None


def render_text(src_page, dst_page):
    """Re-render all text spans as native text at their original positions."""
    for block in src_page.get_text("dict")["blocks"]:
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                text = span.get("text")
                if text is None or not text.strip():
                    continue
                origin = span.get("origin")
                if origin is None:
                    bbox = span["bbox"]
                    origin = [bbox[0], bbox[3] - span.get("size", 10) * 0.25]
                dst_page.insert_text(
                    fitz.Point(origin[0], origin[1]),
                    text,
                    fontname=resolve_font(dst_page, text, map_font(span)),
                    fontsize=span.get("size", 10),
                    color=color_int_to_rgb01(span.get("color", 0)),
                )



# ---------------------------------------------------------------------------
# image (scan) input path
# ---------------------------------------------------------------------------

def find_tessdata():
    """Locate a tesseract language-data dir with eng+rus, or None."""
    candidates = []
    env = os.environ.get("TESSDATA_PREFIX")
    if env:
        candidates.append(Path(env))
    candidates += [
        ROOT / "tessdata",
        Path.home() / ".local" / "share" / "tessdata",
        Path("/usr/share/tessdata"),
    ]
    for c in candidates:
        if (c / "eng.traineddata").is_file() and (c / "rus.traineddata").is_file():
            return c
    return None


def ink_mask_of(im):
    """Bool mask of 'content' pixels: difference from a blurred background
    estimate (works for dark-on-light, light-on-dark and colored-on-white)."""
    import numpy as np
    from PIL import ImageFilter
    a = np.asarray(im).astype(int)
    b = np.asarray(im.filter(ImageFilter.GaussianBlur(6))).astype(int)
    return (np.abs(a - b).max(axis=2) > 45)


def page_background(im):
    """Uniform-page background colour (median of the corner patches)."""
    import numpy as np
    a = np.asarray(im)
    p = np.concatenate([a[:24, :24].reshape(-1, 3), a[:24, -24:].reshape(-1, 3),
                        a[-24:, :24].reshape(-1, 3), a[-24:, -24:].reshape(-1, 3)])
    return np.median(p, axis=0).astype("uint8")


def _row_bands(ink):
    """Text-line bands from the ink row profile (threshold + close-gap merge).
    More reliable than tesseract's line boxes, which fragment and duplicate.
    Returns a list of [y0, y1] inclusive row spans, top to bottom."""
    import numpy as np
    ri = ink.sum(axis=1)
    mx = int(ri.max()) if ri.size else 0
    if mx == 0:
        return []
    thr = max(12, int(0.08 * mx))
    text = ri >= thr
    bands, inb = [], False
    for y in range(len(ri)):
        if text[y]:
            if not inb:
                s, inb = y, True
        elif inb:
            bands.append([s, y - 1]); inb = False
    if inb:
        bands.append([s, len(ri) - 1])
    merged = []
    for bd in bands:
        if merged and bd[0] - merged[-1][1] <= 5:
            merged[-1][1] = bd[1]
        else:
            merged.append(list(bd))
    return merged


def _dot_level(colink):
    """Adaptive ink-per-column threshold separating dotted-leader marks (short)
    from letters/digits (tall). A leader dot is well below the 90th percentile
    of the line's non-empty columns."""
    import numpy as np
    nonz = colink[colink > 0]
    if len(nonz) < 4:
        return 5
    return max(5, int(0.45 * float(np.percentile(nonz, 90))))


def _title_end(colink, bx0, dot_max):
    """Right edge of a line's title text. Walks right from the first word across
    normal word-spaces; the first wide gap (>= min_width) is the dotted leader,
    so the title ends just before it. Returns None when there is no such gap
    (the whole line is title, or no leader)."""
    Wd = len(colink)
    min_width = max(30, int(0.04 * Wd))
    textc = colink > max(dot_max * 1.2, dot_max + 2)
    last = None
    for i in range(bx0, Wd):
        if textc[i]:
            last = i
        elif last is not None:
            j = last + 1
            while j < Wd and not textc[j]:
                j += 1
            if j - (last + 1) >= min_width:
                return last + 1
    return None


def _ocr_tsv(img, tessdata, psm=None, whitelist=None, lang="rus+eng"):
    import tesserocr
    api = tesserocr.PyTessBaseAPI(path=str(tessdata), lang=lang)
    if psm is not None:
        api.SetPageSegMode(psm)
    if whitelist:
        api.SetVariable("tessedit_char_whitelist", whitelist)
    api.SetImage(img)
    return api.GetTSVText(0).strip().splitlines()[1:]


def _words_from_tsv(tsv, ox=0, oy=0):
    """Parse a TSV body into word dicts, offsetting boxes by (ox, oy)."""
    words, seen = [], set()
    for r in tsv:
        f = r.split("\t")
        if len(f) != 12:
            continue
        text = f[11].strip()
        if not text:
            continue
        conf = float(f[10])
        dotlike = bool(DOT_WORD_RE.fullmatch(text))
        if conf < OCR_CONF_MIN and not dotlike:
            continue
        x, y, w, h = int(f[6]), int(f[7]), int(f[8]), int(f[9])
        key = (x, y, w, h, text)
        if key in seen:
            continue
        seen.add(key)
        words.append({
            "x": x + ox, "y": y + oy, "w": w, "h": h,
            "conf": conf, "text": text,
            "order": (int(f[2]), int(f[3]), int(f[4]), int(f[5])),
        })
    return words


def _line_words(imrgb, ink, tessdata, W, H, y0, y1, tess_words):
    """OCR one visual line. If it carries a dotted leader, the title and the
    page number are OCR'd as isolated crops (far cleaner than the dotted line
    as a whole); otherwise tesseract's own words for the line are kept. The
    number is read with a digits-only whitelist; a short mark in the number
    column with no digits is a dash (a section that shares its chapter's
    page). Returns (words, leader_region); leader_region is the (x0, x1) dot
    span or None when the line has no leader."""
    import numpy as np
    NUM_X = int(0.85 * W)               # page-number column starts here
    pad = 8                             # small vertical pad (PSM7 is pad-sensitive)
    arange_W = np.arange(W)
    row = ink[y0:y1 + 1, :]
    colsum = row.sum(axis=0)
    cols = np.nonzero(colsum > 0)[0]
    if len(cols) == 0:
        return [], None
    bx0, bx1 = int(cols.min()), int(cols.max())
    dot_max = _dot_level(colsum)
    t_end = _title_end(colsum, bx0, dot_max)
    if t_end is None or (bx1 - t_end) < 30:     # no dotted leader on this line
        return tess_words, None
    t_end = min(t_end, bx1)
    right_cols = np.nonzero((arange_W >= NUM_X - 15) & (colsum > dot_max))[0]
    n_x0 = int(right_cols.min()) if len(right_cols) else None
    n_x1 = int(right_cols.max()) if len(right_cols) else None
    leader_region = (t_end, n_x0) if (n_x0 is not None and n_x0 > t_end + 4) \
        else (t_end, bx1) if t_end < bx1 - 4 else None
    line_words = []
    if t_end >= bx0 + 24:            # title region worth OCR-ing on its own
        ox, oy = max(0, bx0 - 6), max(0, y0 - pad)
        crop = imrgb.crop((ox, oy, min(W, t_end + 6), min(H, y1 + pad)))
        line_words = _words_from_tsv(_ocr_tsv(crop, tessdata), ox=ox, oy=oy)
    if n_x0 is not None:             # digits in the number column
        crop = imrgb.crop((max(0, n_x0 - 6), max(0, y0 - pad),
                           min(W, n_x1 + 8), min(H, y1 + pad)))
        tsv = _ocr_tsv(crop, tessdata, psm=7, whitelist="0123456789", lang="eng")
        num = "".join(re.findall(r"\d+", " ".join(
            f[11] for r in tsv for f in [r.split("\t")] if len(f) == 12)))
        mark = num if num else "—"  # a mark that is not digits -> dash
        line_words.append({"x": n_x0, "y": y0, "w": max(1, n_x1 - n_x0 + 1),
                           "h": y1 - y0 + 1, "conf": 100.0, "text": mark})
    elif row[:, NUM_X - 15:NUM_X + 40].sum() >= 20:
        # a short mark left of the number column (section shares its page)
        dcols = np.nonzero(row[:, NUM_X - 15:NUM_X + 40].sum(axis=0) > 0)[0]
        if len(dcols):
            dx0 = NUM_X - 15 + int(dcols.min())
            dx1 = NUM_X - 15 + int(dcols.max())
            line_words.append({"x": dx0, "y": y0, "w": max(1, dx1 - dx0 + 1),
                               "h": y1 - y0 + 1, "conf": 60.0, "text": "—"})
    if not line_words:               # split failed — fall back to tesseract
        return tess_words, leader_region
    # TOC section markers: tesseract often misreads the § glyph as 5/S/$/`.
    first = min(line_words, key=lambda w: w["x"])
    m = re.match(r"^[§5Ss$`](\d+\.?)$", first["text"])
    if m:
        first["text"] = "§" + m.group(1)
    line_words.sort(key=lambda w: w["x"])
    return line_words, leader_region


def ocr_words(im):
    """Leader-aware OCR -> (words, leader_mask) or None if tesseract is missing.

    Visual line bands come from the ink row profile (clean, non-duplicating —
    better than tesseract's boxes, which fragment TOC lines). For each band a
    dotted TOC leader — which corrupts tesseract's whole-line read (garbled
    titles, dropped page numbers) — is detected from the column profile; when
    present the title and the page number are OCR'd as isolated crops. Bands
    without a leader (dense justified text) keep tesseract's words in their
    original reading order. Leader dots are returned as a mask so they are not
    later mistaken for non-text graphics."""
    try:
        import numpy as np
        import tesserocr  # noqa: F401
    except ImportError:
        return None
    tessdata = find_tessdata()
    if tessdata is None:
        return None
    try:
        imrgb = im.convert("RGB")
        W, H = imrgb.size
        ink = ink_mask_of(imrgb)
        tsv0 = _ocr_tsv(imrgb, tessdata)
        words_all = _words_from_tsv(tsv0)   # tesseract words, in reading order
        bands = _row_bands(ink)
        leader = np.zeros_like(ink)
        final = []
        for bi, (y0, y1) in enumerate(bands):
            # tesseract words whose vertical centre falls in this band
            band_tess = [w for w in words_all
                         if y0 - 4 <= w["y"] + w["h"] // 2 <= y1 + 4]
            row = ink[y0:y1 + 1, :]
            colsum = row.sum(axis=0)
            cols = np.nonzero(colsum > 0)[0]
            if len(cols) == 0:
                continue
            bx0, bx1 = int(cols.min()), int(cols.max())
            t_end = _title_end(colsum, bx0, _dot_level(colsum))
            is_leader = (t_end is not None and (bx1 - t_end) >= 30
                         and (y1 - y0) <= 44)   # a single line with a dotted run
            if is_leader:
                line_words, lreg = _line_words(imrgb, ink, tessdata, W, H,
                                               y0, y1, band_tess)
                if lreg is not None:
                    leader[y0:y1 + 1, lreg[0]:lreg[1]] = True
                line_words = sorted(line_words, key=lambda w: w["x"])
            else:
                # dense text / no leader: keep tesseract's reading order
                line_words = sorted(band_tess, key=lambda w: w["order"])
            for k, wd in enumerate(line_words):
                wd2 = dict(wd)
                wd2["order"] = (bi, 0, 0, k)
                final.append(wd2)

        final.sort(key=lambda w: w["order"])
        return final, leader
    except Exception as e:  # OCR failure should not lose the whole conversion
        print(f"  ! OCR failed, image-only PDF: {e}")
        return None


def render_word_mask(text, ttf_path):
    """Render a word at 100pt with PIL -> (ink mask cropped to bbox, (top, bottom))."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.truetype(ttf_path, 100)
    l, t, r, b = font.getbbox(text)
    img = Image.new("L", (max(r - l + 6, 4), max(b - t + 6, 4)), 0)
    ImageDraw.Draw(img).text((3 - l, 3 - t), text, font=font, fill=255)
    mask = np.asarray(img) > 128
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return None
    mask = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    return mask, (float(t), float(b))


def iou64(m1, m2):
    """IoU of two binary masks after normalizing to 64px height."""
    import numpy as np
    from PIL import Image

    def n64(m):
        h, w = m.shape
        img = Image.fromarray((m * 255).astype(np.uint8))
        img = img.resize((max(2, int(round(w * 64.0 / h))), 64), Image.NEAREST)
        return np.asarray(img) > 128

    a, b = n64(m1), n64(m2)
    W = max(a.shape[1], b.shape[1])

    def pad(m):
        out = np.zeros((64, W), bool)
        out[:, :m.shape[1]] = m
        return out

    a, b = pad(a), pad(b)
    inter = int((a & b).sum())
    union = int((a | b).sum())
    return inter / union if union else 0.0


def analyze_word(wd, arr, scale):
    """Style-match one word against the scan: returns dict with font name,
    family/style, color (0-1 tuple) and size in points. None if unreadable.
    `scale` is points-per-pixel for the page."""
    import numpy as np
    x, y, w, h = wd["x"], wd["y"], wd["w"], wd["h"]
    if w < 3 or h < 4:
        return None
    H, W = arr.shape[:2]
    y0, x0 = max(0, y - 1), max(0, x - 1)
    y1, x1 = min(H, y + h + 2), min(W, x + w + 2)
    box = arr[y0:y1, x0:x1]
    if box.size == 0:
        return None
    # local background: median of a ring around the box (edge-safe)
    ry0, rx0 = max(0, y - 12), max(0, x - 12)
    ry1, rx1 = min(H, y + h + 13), min(W, x + w + 13)
    inner = np.zeros((ry1 - ry0, rx1 - rx0), bool)
    iy0, ix0 = max(0, y - ry0), max(0, x - rx0)
    iy1, ix1 = min(ry1 - ry0, y + h - ry0), min(rx1 - rx0, x + w - rx0)
    inner[iy0:iy1, ix0:ix1] = True
    ring = arr[ry0:ry1, rx0:rx1][~inner].astype(int)
    bg = np.median(ring, axis=0) if len(ring) else np.array([255, 255, 255])
    bg = tuple(int(c) for c in bg)
    diff = np.abs(box.astype(int) - bg).max(axis=2)
    glyph = diff > 60
    if glyph.sum() < 4:
        return None
    ys, xs = np.nonzero(glyph)
    glyph_crop = glyph[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    # color from high-contrast pixels only (anti-aliased edges are blends)
    strong = diff > 120
    color_px = box[strong] if strong.sum() >= 4 else box[glyph]
    color = tuple(int(c) / 255.0 for c in np.median(color_px, axis=0))
    # actual scan-ink geometry (tesseract boxes can be padded)
    ink_top = y0 + int(ys.min())
    ink_left = x0 + int(xs.min())
    ink_h = int(ys.max() - ys.min() + 1)
    ink_w = int(xs.max() - xs.min() + 1)

    best = None
    for fam, bold, italic, path, name in FONT_CANDIDATES:
        if not os.path.isfile(path):
            continue
        rendered = render_word_mask(wd["text"], path)
        if rendered is None:
            continue
        rmask, (top, bottom) = rendered
        ink_h_100 = bottom - top
        if ink_h_100 <= 0:
            continue
        score = iou64(rmask, glyph_crop)
        if best is None or score > best[0]:
            best = (score, name, path, fam, bold, italic)
    if best is None:
        return None
    _, name, path, fam, bold, italic = best
    rendered = render_word_mask(wd["text"], path)
    rmask, (top, bottom) = rendered
    ink_h_100 = bottom - top
    ink_w_100 = rmask.shape[1]
    # rendered ink must stay within the scan's ink footprint (font aspects
    # differ from the book's) — size from height, capped by width
    size_h = 100.0 * (ink_h * scale) / ink_h_100
    size_w = 100.0 * (ink_w * scale) / ink_w_100
    size = min(size_h, size_w)
    from PIL import ImageFont
    ascent, _descent = ImageFont.truetype(path, 100).getmetrics()
    # distance from ink top to baseline = ascent - ink_top (per PIL origin)
    return {"name": name, "path": path, "fam": fam, "bold": bold,
            "italic": italic, "color": color, "bg": bg, "size": size,
            "size_w": size_w,
            "ink_top": ink_top, "ink_left": ink_left,
            "inktop_to_baseline_frac": (ascent - top) / 100.0,
            "ascent_frac": ascent / 100.0, "score": best[0]}


def content_components(mask, words):
    """Connected components of the ink mask outside (dilated) word boxes ->
    list of non-text graphic bboxes (px), merged by proximity."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter
    H, W = mask.shape
    if words:
        img = Image.new("L", (W, H), 0)
        d = ImageDraw.Draw(img)
        for wd in words:
            d.rectangle([wd["x"], wd["y"], wd["x"] + wd["w"], wd["y"] + wd["h"]], fill=255)
        text_mask = np.asarray(img.filter(ImageFilter.MaxFilter(17))) > 128
    else:
        text_mask = np.zeros_like(mask)
    residual = mask & ~text_mask
    if not residual.any():
        return []

    ys, xs = np.nonzero(residual)
    idx = dict(zip(zip(ys.tolist(), xs.tolist()), range(len(ys))))
    parent = list(range(len(ys)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i, j):
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[ri] = rj

    py, px = ys.tolist(), xs.tolist()
    for i, (yy, xx) in enumerate(zip(py, px)):
        for nb in idx.get((yy, xx + 1)), idx.get((yy + 1, xx)):
            if nb is not None:
                union(i, nb)

    groups = {}
    for i in range(len(ys)):
        groups.setdefault(find(i), []).append(i)

    boxes = []
    for members in groups.values():
        y0 = min(py[i] for i in members)
        y1 = max(py[i] for i in members)
        x0 = min(px[i] for i in members)
        x1 = max(px[i] for i in members)
        boxes.append([x0, y0, x1, y1, len(members)])
    boxes = [b for b in boxes if (b[2] - b[0]) >= 10 and (b[3] - b[1]) >= 10
             and b[4] >= 250]

    # merge boxes that are close (same graphic split into parts)
    merged = True
    while merged:
        merged = False
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, b = boxes[i], boxes[j]
                if (max(a[0], b[0]) - 24 <= min(a[2], b[2]) + 24 and
                        max(a[1], b[1]) - 24 <= min(a[3], b[3]) + 24):
                    boxes[i] = [min(a[0], b[0]), min(a[1], b[1]),
                                max(a[2], b[2]), max(a[3], b[3]),
                                a[4] + b[4]]
                    del boxes[j]
                    merged = True
                    break
            if merged:
                break
    return boxes


def convert_image(src_img, dst_pdf, workdir, html_path=None, dpi_override=None):
    """Convert a scanned page into a one-page standard PDF containing only
    extracted text (same style/layout) + non-text graphic crops. Optionally
    also writes a self-contained HTML rendering (html_path)."""
    import numpy as np
    from PIL import Image

    im = Image.open(src_img).convert("RGB")
    w_px, h_px = im.size
    dpi = dpi_override
    if not dpi:
        try:
            meta = im.info.get("dpi")
            if meta:
                dpi = float(meta[0])
        except (TypeError, ValueError):
            dpi = None
    if not dpi or not (30 <= dpi <= 1200):
        dpi = DEFAULT_SCAN_DPI
    scale = 72.0 / dpi  # points per pixel

    result = ocr_words(im)
    words, leader = (result if result else ([], None))
    ink = ink_mask_of(im)
    if leader is not None and leader.any():
        ink = ink & ~leader  # dot leaders are text, not non-text graphics

    graphics = content_components(ink, words)

    # --- analyze all words (style, color, geometry) — needed both for the
    #     text layer and for punching text out of the graphic crops
    arr = np.asarray(im)
    analyzed = []
    for wd in words:
        info = analyze_word(wd, arr, scale)
        if info is None:
            continue
        analyzed.append((wd, info))

    # words of one line share the book's font size — take the line median
    import statistics
    line_sizes = {}
    for wd, info in analyzed:
        line_sizes.setdefault(wd["order"][:3], []).append(info["size"])
    for key, sizes in line_sizes.items():
        line_sizes[key] = statistics.median(sizes) if len(sizes) >= 2 else sizes[0]

    # --- embed non-text graphics: full-res crops with the OCR'd text regions
    #     inpainted, so text lives only in the text layer (no doubled glyphs)
    html_imgs = []  # base64 graphic records, when html_path is requested
    out = fitz.open()
    page = out.new_page(width=w_px * scale, height=h_px * scale)
    for gi, (gx0, gy0, gx1, gy1, _area) in enumerate(graphics):
        pad = 4
        cx0, cy0 = max(0, gx0 - pad), max(0, gy0 - pad)
        cx1, cy1 = min(w_px, gx1 + 1 + pad), min(h_px, gy1 + 1 + pad)
        crop = np.asarray(im.crop((cx0, cy0, cx1, cy1))).copy()
        for wd, info in analyzed:
            hx0 = max(cx0, wd["x"] - 3) - cx0
            hy0 = max(cy0, wd["y"] - 3) - cy0
            hx1 = min(cx1, wd["x"] + wd["w"] + 4) - cx0
            hy1 = min(cy1, wd["y"] + wd["h"] + 4) - cy0
            if hx1 > hx0 and hy1 > hy0:
                crop[hy0:hy1, hx0:hx1] = info["bg"]
        if html_path is not None:
            html_imgs.append({
                "type": "img",
                "left": cx0 * scale, "top": cy0 * scale,
                "width": (cx1 - cx0) * scale, "height": (cy1 - cy0) * scale,
                "mime": "image/png", "data": _b64_png(crop),
            })
        tmp = workdir / f"graphic_{gi:02d}.png"
        Image.fromarray(crop).save(tmp)
        page.insert_image(fitz.Rect(cx0 * scale, cy0 * scale,
                                    cx1 * scale, cy1 * scale),
                          filename=str(tmp))

    # --- render the extracted text (style-matched, colored, positioned)
    n_text = 0
    text_lines = []
    html_texts = []  # positioned-span records, when html_path is requested
    for wd, info in analyzed:
        # line-consistent size, but never wider than the scan's footprint
        size = min(line_sizes.get(wd["order"][:3], info["size"]), info["size_w"])
        register_embedded_font(page, info["name"], info["path"])
        text = mask_emails(wd["text"])
        # place rendered ink top on the scan's ink top; baseline from font metrics
        origin = fitz.Point(info["ink_left"] * scale,
                            info["ink_top"] * scale
                            + info["inktop_to_baseline_frac"] * size)
        page.insert_text(origin, text, fontname=info["name"], fontsize=size,
                         color=info["color"])
        n_text += 1
        line_key = wd["order"][:3]
        if not text_lines or text_lines[-1][0] != line_key:
            text_lines.append((line_key, []))
        text_lines[-1][1].append(text)
        if html_path is not None:
            html_texts.append({
                "type": "text",
                "left": info["ink_left"] * scale,
                # align the span's ink top to the scan's ink top (line box sits
                # above the ink by ascent - ink_top)
                "top": info["ink_top"] * scale
                       - (info["ascent_frac"] - info["inktop_to_baseline_frac"]) * size,
                "size": size,
                "text": text,
                "family": info["fam"],
                "bold": info["bold"],
                "italic": info["italic"],
                "color": _css_color(info["color"]),
            })

    out.save(dst_pdf, garbage=3, deflate=True)
    text_path = dst_pdf.with_name(dst_pdf.stem + "_text.txt")
    body = "\n".join(" ".join(parts) for _, parts in text_lines)
    text_path.write_text((body + "\n") if body
                         else "(no OCR text layer — tesseract unavailable)\n",
                         encoding="utf-8")
    if html_path is not None:
        write_html_document(Path(src_img).stem,
                            [(w_px * scale, h_px * scale, html_imgs + html_texts)],
                            Path(html_path))
    return n_text, len(graphics), text_path


# ---------------------------------------------------------------------------
# HTML output (self-contained: text as positioned spans, images as base64)
# ---------------------------------------------------------------------------

def _css_color(rgb01):
    return "#%02x%02x%02x" % tuple(int(round(c * 255)) for c in rgb01)


def _font_css(family, bold=False, italic=False):
    fam = ("Liberation Serif, 'Times New Roman', Georgia, serif"
           if family == "serif" else
           "Liberation Sans, Arial, Helvetica, sans-serif")
    parts = [f"font-family:{fam}"]
    if bold:
        parts.append("font-weight:700")
    if italic:
        parts.append("font-style:italic")
    return ";".join(parts)


def write_html_document(title, pages, dst_html):
    """pages: list of (width_px, height_px, records); records: text/img dicts
    with page-relative coordinates in CSS px. Writes one self-contained
    .html file (no external assets)."""
    import numpy as np  # noqa: F401  (records may carry numpy-free fields only)
    chunks = [
        "<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n",
        f"<title>{html_mod.escape(title)}</title>\n<style>\n"
        "body{margin:24px auto;background:#e8e8ee;font-size:14px;}\n"
        ".page{position:relative;margin:0 auto 24px;background:#fff;\n"
        "       overflow:hidden;box-shadow:0 1px 6px rgba(0,0,0,.25);}\n"
        ".w{position:absolute;white-space:nowrap;line-height:1;}\n"
        ".page img{position:absolute;}\n"
        "</style>\n</head>\n<body>\n",
    ]
    for (w, h, records) in pages:
        chunks.append(f'<div class="page" style="width:{int(w)}px;height:{int(h)}px">\n')
        for r in sorted(records, key=lambda r: (r["type"] != "img", r.get("top", 0))):
            if r["type"] == "img":
                chunks.append(
                    f'<img style="left:{r["left"]:.1f}px;top:{r["top"]:.1f}px;'
                    f'width:{r["width"]:.1f}px;height:{r["height"]:.1f}px" '
                    f'src="data:{r["mime"]};base64,{r["data"]}">\n')
            else:
                style = ("left:%.1fpx;top:%.1fpx;font-size:%.1fpx;%s;color:%s"
                         % (r["left"], r["top"], r["size"],
                            _font_css(r["family"], r.get("bold"), r.get("italic")),
                            r["color"]))
                chunks.append(f'<span class="w" style="{style}">'
                              f'{html_mod.escape(r["text"])}</span>\n')
        chunks.append("</div>\n")
    chunks.append("</body>\n</html>\n")
    dst_html.write_text("".join(chunks), encoding="utf-8")


def _b64_png(arr):
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def pdf_to_html_pages(doc):
    """Build (w, h, records) per page of a PDF source: vector text as
    positioned spans (original font metrics, colors), raster images as
    base64 PNGs at their original placement."""
    pages = []
    for src_page in doc:
        w, h = src_page.rect.width, src_page.rect.height
        records = []
        for img in src_page.get_image_info(xrefs=True):
            xref = img.get("xref")
            if not xref:
                continue
            try:
                info = doc.extract_image(xref)
            except Exception:
                continue
            bbox = img["bbox"]
            records.append({
                "type": "img",
                "left": bbox[0], "top": bbox[1],
                "width": bbox[2] - bbox[0], "height": bbox[3] - bbox[1],
                "mime": f"image/{info.get('ext', 'png').lower()}",
                "data": base64.b64encode(info["image"]).decode("ascii"),
            })
        for block in src_page.get_text("dict")["blocks"]:
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    text = span.get("text") or ""
                    if not text.strip():
                        continue
                    bbox = span["bbox"]
                    flags = int(span.get("flags", 0))
                    records.append({
                        "type": "text",
                        "left": bbox[0], "top": bbox[1],
                        "size": span.get("size", 10),
                        "text": mask_emails(text),
                        "family": "serif" if flags & 4 else "sans",
                        "bold": bool(flags & 32),
                        "italic": bool(flags & 2),
                        "color": _css_color(color_int_to_rgb01(span.get("color", 0))),
                    })
        pages.append((w, h, records))
    return pages


def convert(src_pdf, dst_pdf, html_path=None):
    doc = fitz.open(src_pdf)
    out = fitz.open()
    for src_page in doc:
        dst_page = out.new_page(width=src_page.rect.width,
                                height=src_page.rect.height)
        render_drawings(src_page, dst_page)
        render_images(doc, src_page, dst_page)
        render_text(src_page, dst_page)
    out.save(dst_pdf, garbage=3, deflate=True)
    text_path = _text_byproduct(dst_pdf, doc)
    if html_path is not None:
        write_html_document(Path(src_pdf).stem, pdf_to_html_pages(doc), html_path)
        print(f"  html: {html_path}")
    return doc.page_count, text_path


def _text_byproduct(dst, doc=None, body=None):
    """Write the anonymized <name>_text.txt next to the output and return it."""
    text_path = dst.with_name(dst.stem + "_text.txt")
    if body is None:
        body = mask_emails("".join(page.get_text("text") for page in doc))
    text_path.write_text(body + "\n", encoding="utf-8")
    return text_path


def _default_inputs():
    inputs = sorted((ROOT / "input").glob("*.pdf"))
    inputs += sorted(p for p in (ROOT / "input").iterdir()
                     if p.suffix.lower() in IMAGE_EXTS)
    return inputs


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="convert.py",
        description="Convert PDFs and scanned-page images (PNG/JPG/TIFF) into "
                    "standard PDFs with extracted, selectable text and non-text "
                    "images, preserving the original style and layout. "
                    "Optionally writes a self-contained HTML rendering.")
    ap.add_argument("files", nargs="*", type=Path,
                    help="input PDF/image files (default: input/*.pdf and "
                         "image files in input/)")
    ap.add_argument("-o", "--output", type=Path, default=None,
                    help="output file for a single input; use a .pdf or .html "
                         "extension to choose the format (default: "
                         "output/<name>.pdf)")
    ap.add_argument("--html", action="store_true",
                    help="also write a self-contained .html version of each "
                         "input (text as styled spans, graphics as embedded "
                         "images)")
    ap.add_argument("--dpi", type=int, default=None,
                    help="assumed scan DPI for image input without dpi "
                         f"metadata (default: {DEFAULT_SCAN_DPI})")
    args = ap.parse_args(argv)

    inputs = [a for a in args.files] if args.files else _default_inputs()
    if not inputs:
        print("no input files found (expected input/*.pdf, input/*.png, ... "
              "or paths as arguments)")
        return 1
    if args.output is not None and len(inputs) != 1:
        ap.error("--output/-o requires exactly one input file")
    if args.output is not None and args.output.suffix.lower() not in (
            ".pdf", ".html"):
        ap.error("output file must end in .pdf or .html")
    # -o naming the .html file makes HTML the primary output (a PDF is still
    # written next to it); otherwise the PDF is primary and --html adds one.
    html_is_primary = args.output is not None and \
        args.output.suffix.lower() == ".html"

    OUTPUT_DIR.mkdir(exist_ok=True)
    import tempfile
    rc = 0
    with tempfile.TemporaryDirectory(prefix="aiconvert-") as td:
        workdir = Path(td)
        for src in inputs:
            if not src.is_file():
                print(f"skip (missing): {src}")
                rc = 1
                continue
            if args.output is not None:
                if html_is_primary:
                    html_path, pdf_path = args.output, args.output.with_suffix(".pdf")
                else:
                    pdf_path = args.output
                    html_path = pdf_path.with_suffix(".html") if args.html else None
            else:
                pdf_path = OUTPUT_DIR / (src.stem + ".pdf")
                html_path = OUTPUT_DIR / (src.stem + ".html") if args.html else None
            try:
                if src.suffix.lower() in IMAGE_EXTS:
                    n_text, n_graph, text_path = convert_image(
                        src, pdf_path, workdir,
                        html_path=html_path, dpi_override=args.dpi)
                    primary = html_path if html_is_primary else pdf_path
                    print(f"{src} -> {primary} (text words: {n_text}, "
                          f"graphics: {n_graph}); text: {text_path}")
                else:
                    pages, text_path = convert(src, pdf_path, html_path=html_path)
                    primary = html_path if html_is_primary else pdf_path
                    print(f"{src} -> {primary} ({pages} page(s)); text: {text_path}")
            except Exception as e:  # keep going with the remaining inputs
                print(f"error converting {src}: {e}")
                rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
