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

Usage: python3 convert.py [FILE ...]
       (default: input/*.pdf + input/*.png + input/*.jpg + input/*.tiff)

Dependencies: PyMuPDF; for image input also tesserocr + tesseract language
data (eng, rus) — searched in $TESSDATA_PREFIX, ./tessdata,
~/.local/share/tessdata, /usr/share/tessdata.
"""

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


def convert(src_pdf, dst_pdf):
    doc = fitz.open(src_pdf)
    out = fitz.open()
    for src_page in doc:
        dst_page = out.new_page(width=src_page.rect.width,
                                height=src_page.rect.height)
        render_drawings(src_page, dst_page)
        render_images(doc, src_page, dst_page)
        render_text(src_page, dst_page)
    out.save(dst_pdf, garbage=3, deflate=True)
    text_path = dst_pdf.with_name(dst_pdf.stem + "_text.txt")
    text_path.write_text(mask_emails("".join(page.get_text("text") for page in doc)),
                         encoding="utf-8")
    return doc.page_count, text_path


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


def ocr_words(im):
    """OCR the (enhanced) image -> word dicts with TSV reading-order keys.
    Returns (words, None) if tesseract is unavailable."""
    try:
        import tesserocr
    except ImportError:
        return None
    tessdata = find_tessdata()
    if tessdata is None:
        return None
    try:
        api = tesserocr.PyTessBaseAPI(path=str(tessdata), lang="rus+eng")
        api.SetImage(im.convert("RGB"))
        words, seen = [], set()
        for r in api.GetTSVText(0).strip().splitlines()[1:]:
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
            key = (f[6], f[7], f[8], f[9], text)
            if key in seen:
                continue
            seen.add(key)
            words.append({
                "x": int(f[6]), "y": int(f[7]), "w": int(f[8]), "h": int(f[9]),
                "conf": conf, "text": text,
                "order": (int(f[2]), int(f[3]), int(f[4]), int(f[5])),
            })
        words.sort(key=lambda w: w["order"])
        return words, None  # ink mask computed by the caller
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
            "inktop_to_baseline_frac": (ascent - top) / 100.0, "score": best[0]}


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


def convert_image(src_img, dst_pdf, workdir):
    """Convert a scanned page into a one-page standard PDF containing only
    extracted text (same style/layout) + non-text graphic crops."""
    import numpy as np
    from PIL import Image

    im = Image.open(src_img).convert("RGB")
    w_px, h_px = im.size
    dpi = None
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
    words, ink = (result if result else ([], None))
    if ink is None:
        ink = ink_mask_of(im)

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
        tmp = workdir / f"graphic_{gi:02d}.png"
        Image.fromarray(crop).save(tmp)
        page.insert_image(fitz.Rect(cx0 * scale, cy0 * scale,
                                    cx1 * scale, cy1 * scale),
                          filename=str(tmp))

    # --- render the extracted text (style-matched, colored, positioned)
    n_text = 0
    text_lines = []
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

    out.save(dst_pdf, garbage=3, deflate=True)
    text_path = dst_pdf.with_name(dst_pdf.stem + "_text.txt")
    body = "\n".join(" ".join(parts) for _, parts in text_lines)
    text_path.write_text((body + "\n") if body
                         else "(no OCR text layer — tesseract unavailable)\n",
                         encoding="utf-8")
    return n_text, len(graphics), text_path


def main():
    args = sys.argv[1:]
    if args:
        inputs = [Path(a) for a in args]
    else:
        inputs = sorted((ROOT / "input").glob("*.pdf"))
        inputs += sorted(p for p in (ROOT / "input").iterdir()
                         if p.suffix.lower() in IMAGE_EXTS)
    if not inputs:
        print("no input files found (expected input/*.pdf, input/*.png, ... "
              "or paths as arguments)")
        return 1
    OUTPUT_DIR.mkdir(exist_ok=True)
    import tempfile
    with tempfile.TemporaryDirectory(prefix="aiconvert-") as td:
        workdir = Path(td)
        for src in inputs:
            if not src.is_file():
                print(f"skip (missing): {src}")
                continue
            dst = OUTPUT_DIR / src.with_suffix(".pdf").name
            if src.suffix.lower() in IMAGE_EXTS:
                n_text, n_graph, text_path = convert_image(src, dst, workdir)
                print(f"{src} -> {dst} (1 page, text words: {n_text}, "
                      f"graphics: {n_graph}); text: {text_path}")
            else:
                pages, text_path = convert(src, dst)
                print(f"{src} -> {dst} ({pages} page(s)); text: {text_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
