#!/usr/bin/env python3
"""Convert input PDF(s) and image file(s) into standard PDFs with extracted
text and images, preserving the layout of the original pages.

PDF input — for every page the script rebuilds a clean page in a new
document, in z-order:
  1. vector decorations (lines, arrows, rectangles)  -> redrawn as paths
  2. embedded raster images (e.g. rack layout tables) -> re-embedded at
     their original position and size
  3. text                                            -> re-rendered as native
     (selectable) text using base-14 fonts, original size/color/position

Image input (PNG/JPG/TIFF scans, e.g. textbook pages) — each image becomes a
one-page standard PDF:
  1. the scan is embedded at full resolution, page sized from the image DPI
     (metadata, or 150 dpi default for typical scans)
  2. an invisible OCR text layer is added (tesseract via tesserocr,
     rus+eng) so the text is selectable/searchable
  3. plain-text extraction is written as a by-product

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


_EMBED_FONT_CANDIDATES = (
    ("liberation", "/usr/share/fonts/liberation-sans/LiberationSans-Regular.ttf"),
    ("dejavu", "/usr/share/fonts/dejavu/DejaVuSans.ttf"),
)
_embed_registered = set()


def cp1252_only(text):
    try:
        text.encode("cp1252")
        return True
    except UnicodeEncodeError:
        return False


def resolve_font(page, text, base_name):
    """Base-14 Helvetica (WinAnsi/cp1252) cannot encode Cyrillic & friends;
    for such text embed a Unicode TTF (Liberation Sans = Helvetica metrics)."""
    if cp1252_only(text):
        return base_name
    for name, path in _EMBED_FONT_CANDIDATES:
        if os.path.isfile(path):
            key = (id(page), name)
            if key not in _embed_registered:
                page.insert_font(fontname=name, fontfile=path)
                _embed_registered.add(key)
            return name
    return base_name


def color_int_to_rgb01(v):
    """PDF integer color (0xRRGGBB) -> (r, g, b) in [0, 1]."""
    return (((v >> 16) & 255) / 255.0, ((v >> 8) & 255) / 255.0, (v & 255) / 255.0)


def map_font(span):
    """Map an arbitrary embedded font to a base-14 font name,
    preserving bold/italic so the standard PDF stays portable and small."""
    bold = bool(span.get("flags", 0) & (1 << 4))
    italic = bool(span.get("flags", 0) & (1 << 1))
    if italic:
        return "heit" if bold else "heli"
    return "hebo" if bold else "helv"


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
            # closed/open polygon (Impress arrows etc.) -> one polyline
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


def mask_emails(text):
    """Anonymize e-mail addresses in committed text (CLAUDE.md: never commit
    real logins, usernames, names, e-mails)."""
    return EMAIL_RE.sub(EMAIL_PLACEHOLDER, text)


def find_tessdata():
    """Locate a tesseract language-data dir with eng+rus, or None."""
    import os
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


def ocr_lines(img_path):
    """OCR an image -> list of line dicts {x0, y_bottom, h, words} in pixels,
    in reading order. Returns None if tesseract is unavailable or fails."""
    try:
        import tesserocr
        from PIL import Image
    except ImportError:
        return None
    tessdata = find_tessdata()
    if tessdata is None:
        return None
    try:
        api = tesserocr.PyTessBaseAPI(path=str(tessdata), lang="rus+eng")
        api.SetImage(Image.open(img_path))
        lines = {}
        for r in api.GetTSVText(0).strip().splitlines()[1:]:
            f = r.split("\t")
            if len(f) != 12 or not f[11].strip() or float(f[10]) < OCR_CONF_MIN:
                continue
            key = (f[2], f[3], f[4])  # (block, paragraph, line) — reading order
            L = lines.setdefault(key, {"words": [], "x0": 10**9,
                                       "y_bottom": 0, "h": 0})
            x, y, h = int(f[6]), int(f[7]), int(f[9])
            L["words"].append(f[11])
            L["x0"] = min(L["x0"], x)
            L["y_bottom"] = max(L["y_bottom"], y + h)
            L["h"] = max(L["h"], h)
        return list(lines.values())
    except Exception as e:  # OCR failure should not lose the whole conversion
        print(f"  ! OCR failed, image-only PDF: {e}")
        return None


def convert_image(src_img, dst_pdf):
    """Convert a scanned page image into a one-page standard PDF with an
    invisible OCR text layer (image stays the visual source of truth)."""
    from PIL import Image

    im = Image.open(src_img)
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

    out = fitz.open()
    page = out.new_page(width=w_px * scale, height=h_px * scale)
    page.insert_image(page.rect, filename=str(src_img), keep_proportion=True)

    lines = ocr_lines(src_img)
    text_out = []
    if lines is not None:
        # Helvetica (base-14, WinAnsi) covers Cyrillic; invisible text layer.
        # One text object per OCR line with a single shared baseline, so any
        # viewer/text extractor rebuilds whole lines (not word-by-word).
        for L in lines:
            text = mask_emails(" ".join(L["words"]))
            size = L["h"] * scale * 1.08  # box height -> Helvetica em
            origin = fitz.Point(L["x0"] * scale,
                                L["y_bottom"] * scale - 0.21 * size)
            page.insert_text(origin, text,
                             fontname=resolve_font(page, text, "helv"),
                             fontsize=size, color=(0, 0, 0), render_mode=3)
            text_out.append(text)
    out.save(dst_pdf, garbage=3, deflate=True)

    text_path = dst_pdf.with_name(dst_pdf.stem + "_text.txt")
    text_path.write_text("\n".join(text_out) + "\n" if text_out
                         else "(no OCR text layer — tesseract unavailable)\n",
                         encoding="utf-8")
    return len(text_out), text_path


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
    for src in inputs:
        if not src.is_file():
            print(f"skip (missing): {src}")
            continue
        dst = OUTPUT_DIR / src.with_suffix(".pdf").name
        if src.suffix.lower() in IMAGE_EXTS:
            n_lines, text_path = convert_image(src, dst)
            kind = "OCR text lines" if n_lines else "image-only (no OCR)"
            print(f"{src} -> {dst} (1 page, {kind}: {n_lines}); text: {text_path}")
        else:
            pages, text_path = convert(src, dst)
            print(f"{src} -> {dst} ({pages} page(s)); text: {text_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
