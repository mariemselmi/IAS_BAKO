"""Crop the two Phase 2 diagrams (AS-IS swimlane, TO-BE architecture) out of the original report
PDF as vector PDFs, so the rebuilt LaTeX source uses the same drawings. Run with system Python
(PyMuPDF): python report/figures/scripts/crop_phase2_figures.py"""
from pathlib import Path

import fitz

HERE = Path(__file__).resolve().parents[2]
SRC = HERE / "original" / "main_phase2.pdf"
OUT = HERE / "figures"


def figure_box(page, caption):
    """Union of the vector drawings above the caption on the same column."""
    cap = page.search_for(caption)[0]
    rects = [d["rect"] for d in page.get_drawings() if d["rect"].y1 <= cap.y0 + 1 and d["rect"].width < page.rect.width]
    rects = [r for r in rects if (r.x0 < cap.x1 and r.x1 > cap.x0 - 5) or cap.width > page.rect.width / 2]
    box = fitz.Rect(rects[0])
    for r in rects[1:]:
        box |= r
    # include text inside the drawing area (labels)
    for b in page.get_text("blocks"):
        r = fitz.Rect(b[:4])
        if r.y1 <= cap.y0 and box.intersects(r):
            box |= r
    return box + (-2, -2, 2, 2), cap


def crop(page_no, caption, name):
    src = fitz.open(SRC)
    page = src[page_no]
    box, cap = figure_box(page, caption)
    out = fitz.open()
    p = out.new_page(width=box.width, height=box.height)
    p.show_pdf_page(p.rect, src, page_no, clip=box)
    out.save(OUT / name)
    print(name, [round(v, 1) for v in box], "caption at", round(cap.y0, 1))


crop(1, "Fig. 1.", "fig_asis_swimlane.pdf")
crop(3, "Fig. 2.", "fig_tobe_architecture.pdf")
