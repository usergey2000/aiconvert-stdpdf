#!/usr/bin/env python3
"""Convert input PDF(s) into standard PDFs with extracted text and images,
preserving the layout of the original pages.

For every page of the input PDF the script rebuilds a clean page in a new
document, in z-order:
  1. vector decorations (lines, arrows, rectangles)  -> redrawn as paths
  2. embedded raster images (e.g. rack layout tables) -> re-embedded at
     their original position and size
  3. text                                            -> re-rendered as native
     (selectable) text using base-14 fonts, original size/color/position

Outputs, per input file:
  output/<name>.pdf       the standard PDF
  output/<name>_text.txt  plain-text extraction (by-product)

Usage: python3 convert.py [PDF ...]   (default: input/*.pdf)
"""

import sys
from pathlib import Path

try:
    import pymupdf as fitz
except ImportError:  # older PyMuPDF
    import fitz  # type: ignore

ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / "output"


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
                    fontname=map_font(span),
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
    text_path.write_text("".join(page.get_text("text") for page in doc),
                         encoding="utf-8")
    return doc.page_count, text_path


def main():
    args = sys.argv[1:]
    inputs = [Path(a) for a in args] if args else sorted((ROOT / "input").glob("*.pdf"))
    if not inputs:
        print("no input PDFs found (expected input/*.pdf or paths as arguments)")
        return 1
    OUTPUT_DIR.mkdir(exist_ok=True)
    for src in inputs:
        if not src.is_file():
            print(f"skip (missing): {src}")
            continue
        dst = OUTPUT_DIR / src.name
        pages, text_path = convert(src, dst)
        print(f"{src} -> {dst} ({pages} page(s)); text: {text_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
