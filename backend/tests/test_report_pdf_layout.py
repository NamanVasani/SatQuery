"""PDF layout: Full HD captions, page count footer, local scripts kept."""

import io

from PIL import Image
from pypdf import PdfReader

from app import report_pdf


def _png(size=(1920, 1920)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (30, 120, 60)).save(buffer, "PNG")
    return buffer.getvalue()


def test_image_caption_names_full_hd():
    assert report_pdf.image_caption("Before", (1920, 1920)) == "Before · Full HD, 1920 × 1920 px"
    assert report_pdf.image_caption("Upload", (800, 600)) == "Upload · 800 × 600 px"


def test_pdf_has_page_count_captions_and_local_names():
    report = {
        "module": "Optical Analysis",
        "question": "How much vegetation?",
        "created_at": "2026-12-11T10:00:00Z",
        "area": "Dubai (دبي), Delhi (दिल्ली)",
        "answer": "About 23.4% of the clear area is vegetation.",
        "details": [],
        "charts": [],
        "limitations": [],
        "credits": ["Copernicus Sentinel data"],
    }
    pdf = report_pdf.render_pdf(report, [("Before", "image/png", _png()), ("After", "image/png", _png()), ("Highlight", "image/png", _png())])
    reader = PdfReader(io.BytesIO(pdf))
    text = "\n".join(page.extract_text() for page in reader.pages)
    pages = len(reader.pages)
    assert f"Page 1 of {pages}" in text
    assert "Full HD, 1920 × 1920 px" in text
    assert "Analysis report" in text and "23.4%" in text
    assert b"NotoSansArabic" in pdf and b"NotoSansDevanagari" in pdf


def test_no_empty_heading_left_at_the_bottom_of_a_page():
    """Final real-use run: an empty "Graphs" heading sat at the bottom of page 1, its graph on page 2."""
    for filler in range(0, 60, 2):
        report = {
            "module": "Optical Analysis",
            "question": "How much vegetation?",
            "created_at": "2026-12-11T10:00:00Z",
            "area": "Pune",
            "answer": "About 23.4% of the clear area is vegetation.",
            "details": [f"Detail line {i}" for i in range(filler)],
            "charts": [{"title": "Vegetation coverage", "unit": "%", "bars": [{"label": f"Bar {i}", "value": i} for i in range(6)]}],
            "limitations": ["One picture."],
            "credits": ["Copernicus Sentinel-2."],
        }
        pages = [page.extract_text() for page in PdfReader(io.BytesIO(report_pdf.render_pdf(report, []))).pages]
        for text in pages:
            if "Graphs" in text:
                assert "Vegetation coverage" in text, f"Graphs heading alone on a page (filler {filler})"
