"""Readable PDF export of one saved analysis (title, question, answer, images, graphs, credits)."""

import io
import re
from pathlib import Path
from datetime import datetime

from fpdf import FPDF
from PIL import Image

BLUE = (36, 107, 254)
INK = (15, 23, 42)
MUTED = (100, 116, 139)
BAR_COLOURS = [(36, 107, 254), (16, 185, 129), (245, 158, 11), (239, 68, 68), (14, 165, 233), (132, 204, 22)]
FONTS = Path(__file__).resolve().parent / "fonts"
# DejaVu Sans covers Latin, Greek, Cyrillic and most symbols (check marks, arrows, degrees);
# Noto Sans Devanagari, Arabic (also Urdu and Persian) and Bengali are fallbacks for local place names.
FONT = "DejaVu"
FALLBACKS = (  # (family, regular file, bold file)
    ("NotoDevanagari", "NotoSansDevanagari-Regular.ttf", "NotoSansDevanagari-Regular.ttf"),
    ("NotoArabic", "NotoSansArabic-Regular.ttf", "NotoSansArabic-Bold.ttf"),
    ("NotoBengali", "NotoSansBengali-Regular.ttf", "NotoSansBengali-Regular.ttf"),
)
_LOCAL_PART = re.compile(r" \(([^()]*)\)")


_GLYPHS: set[int] | None = None


def _glyphs() -> set[int]:
    """Code points the bundled fonts (DejaVu Sans + Noto Sans Devanagari) can draw."""
    global _GLYPHS
    if _GLYPHS is None:
        from fontTools.ttLib import TTFont

        _GLYPHS = set()
        for name in ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf", *(f for _, f, _ in FALLBACKS)):
            _GLYPHS |= set(TTFont(str(FONTS / name)).getBestCmap())
    return _GLYPHS


def _text(value: object) -> str:
    """Text for the PDF. A bracketed local name the fonts cannot draw (e.g. "Tokyo (東京都)") is left out,
    since the English name is already there. Other undrawable characters become a visible box instead of
    silently disappearing, so the reader knows something was there."""
    glyphs = _glyphs()

    def drawable(text: str) -> bool:
        return all(c.isspace() or ord(c) in glyphs or ord(c) < 32 for c in text)

    text = _LOCAL_PART.sub(lambda m: m.group(0) if drawable(m.group(1)) else "", str(value))
    return "".join(c if drawable(c) else "\u25a1" for c in text)


def _setup_fonts(pdf: FPDF) -> None:
    pdf.add_font(FONT, "", str(FONTS / "DejaVuSans.ttf"))
    pdf.add_font(FONT, "B", str(FONTS / "DejaVuSans-Bold.ttf"))
    for family, regular, bold in FALLBACKS:
        pdf.add_font(family, "", str(FONTS / regular))
        pdf.add_font(family, "B", str(FONTS / bold))
    pdf.set_fallback_fonts([family for family, _, _ in FALLBACKS], exact_match=False)
    try:  # joins Arabic/Devanagari letters and orders right-to-left text when uharfbuzz is installed
        pdf.set_text_shaping(True)
    except Exception:  # noqa: BLE001 - shaping is optional; letters still render without it
        pass


def _date(value: str) -> str:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).strftime("%d %b %Y, %H:%M UTC")
    except (TypeError, ValueError):
        return _text(value or "")


class _Report(FPDF):
    def footer(self):
        self.set_y(-12)
        self.set_font(FONT, size=8)
        self.set_text_color(*MUTED)
        self.cell(0, 6, f"SatQuery AI report - page {self.page_no()}", align="C")


def _heading(pdf: FPDF, text: str) -> None:
    if pdf.get_y() + 25 > pdf.h - pdf.b_margin:
        pdf.add_page()
    pdf.ln(3)
    pdf.set_font(FONT, "B", 12)
    pdf.set_text_color(*BLUE)
    pdf.cell(0, 7, _text(text), new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(*INK)


def _field(pdf: FPDF, label: str, value: str) -> None:
    pdf.set_font(FONT, "B", 10)
    pdf.cell(28, 6, _text(label))
    pdf.set_font(FONT, size=10)
    pdf.multi_cell(0, 6, _text(value), new_x="LMARGIN", new_y="NEXT")


def _images(pdf: FPDF, images: list[tuple[str, str, bytes]]) -> None:
    width = (pdf.epw - 6) / 2
    for i in range(0, len(images), 2):
        row = images[i : i + 2]
        sizes = []
        for _, _, data in row:
            with Image.open(io.BytesIO(data)) as picture:
                sizes.append(picture.size)
        height = max(width * h / w for w, h in sizes) if sizes else width
        if pdf.get_y() + height + 10 > pdf.h - pdf.b_margin:
            pdf.add_page()
        top = pdf.get_y()
        for j, ((name, _, data), (w, h)) in enumerate(zip(row, sizes)):
            x = pdf.l_margin + j * (width + 6)
            pdf.image(io.BytesIO(data), x=x, y=top, w=width, h=width * h / w)
            pdf.set_xy(x, top + height + 1)
            pdf.set_font(FONT, size=8)
            pdf.set_text_color(*MUTED)
            pdf.cell(width, 4, _text(name), align="C")
        pdf.set_text_color(*INK)
        pdf.set_y(top + height + 8)


def _chart(pdf: FPDF, chart: dict) -> None:
    bars = chart.get("bars") or []
    if not bars:
        return
    unit = chart.get("unit") or ""
    row_h, label_w = 7, 55
    needed = 10 + row_h * len(bars)
    if pdf.get_y() + needed > pdf.h - pdf.b_margin:
        pdf.add_page()
    pdf.set_font(FONT, "B", 10)
    pdf.cell(0, 6, _text(chart.get("title", "")), new_x="LMARGIN", new_y="NEXT")
    values = [float(bar.get("value", 0)) for bar in bars]
    scale = max(abs(v) for v in values) or 1
    track = pdf.epw - label_w - 28
    for i, (bar, value) in enumerate(zip(bars, values)):
        y = pdf.get_y()
        pdf.set_font(FONT, size=9)
        pdf.set_xy(pdf.l_margin, y)
        pdf.cell(label_w, row_h - 1, _text(bar.get("label", "")))
        pdf.set_fill_color(226, 232, 240)
        pdf.rect(pdf.l_margin + label_w, y + 1, track, row_h - 3, style="F")
        pdf.set_fill_color(*BAR_COLOURS[i % len(BAR_COLOURS)])
        pdf.rect(pdf.l_margin + label_w, y + 1, max(0.6, track * abs(value) / scale), row_h - 3, style="F")
        pdf.set_xy(pdf.l_margin + label_w + track + 2, y)
        pdf.cell(26, row_h - 1, _text(f"{value:g}{unit}"))
        pdf.set_y(y + row_h)
    pdf.ln(3)


def before_after_first(images: list[tuple[str, str, bytes]]) -> list[tuple[str, str, bytes]]:
    """Put the true-colour Before and After pictures first, so the PDF shows them side by side."""

    def rank(item: tuple[str, str, bytes]) -> int:
        name = item[0].casefold()
        return 0 if name.startswith("before") else 1 if name.startswith("after") else 2

    return sorted(images, key=rank)


def render_pdf(report: dict, images: list[tuple[str, str, bytes]]) -> bytes:
    """Build the PDF for a saved report and its images [(name, mime, bytes)]."""
    pdf = _Report(format="A4")
    _setup_fonts(pdf)
    pdf.set_auto_page_break(auto=True, margin=16)
    pdf.set_title(_text(f"SatQuery report - {report.get('module', '')}"))
    pdf.set_author("SatQuery AI")
    pdf.add_page()
    pdf.set_font(FONT, "B", 18)
    pdf.set_text_color(*INK)
    pdf.cell(0, 10, "SatQuery AI – Analysis report", new_x="LMARGIN", new_y="NEXT")
    pdf.set_draw_color(*BLUE)
    pdf.set_line_width(0.6)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.l_margin + pdf.epw, pdf.get_y())
    pdf.ln(3)
    _field(pdf, "Module", report.get("module", ""))
    _field(pdf, "Question", report.get("question", ""))
    _field(pdf, "Date", _date(report.get("created_at", "")))
    _field(pdf, "Area", report.get("area", ""))
    _heading(pdf, "Answer")
    pdf.set_font(FONT, size=11)
    pdf.multi_cell(0, 6, _text(report.get("answer", "")), new_x="LMARGIN", new_y="NEXT")
    for line in report.get("details", []):
        pdf.set_font(FONT, size=9)
        pdf.set_text_color(*MUTED)
        pdf.multi_cell(0, 5, _text(line), new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(*INK)
    if images:
        _heading(pdf, "Images")
        _images(pdf, before_after_first(images))
    charts = [chart for chart in report.get("charts", []) if chart.get("bars")]
    if charts:
        _heading(pdf, "Graphs")
        for chart in charts:
            _chart(pdf, chart)
    if report.get("limitations"):
        _heading(pdf, "Limitations")
        pdf.set_font(FONT, size=9)
        for line in report["limitations"]:
            pdf.multi_cell(0, 5, _text(f"- {line}"), new_x="LMARGIN", new_y="NEXT")
    _heading(pdf, "Data sources")
    pdf.set_font(FONT, size=9)
    for line in report.get("credits") or ["SatQuery AI"]:
        pdf.multi_cell(0, 5, _text(line), new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())
