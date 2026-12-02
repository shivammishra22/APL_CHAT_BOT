"""Generate one sample of every supported type into data/ (for testing the parsers)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402
import pymupdf as fitz  # noqa: E402
from docx import Document  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from app.config import get_settings  # noqa: E402

D = get_settings().data_dir


def _font(size):
    for f in ("DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            pass
    return ImageFont.load_default()


def text_image(lines, size=(1400, 500)):
    img = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        d.text((40, 40 + i * 60), line, fill="black", font=_font(36))
    return img


def main():
    for dept in ("IT", "HR", "Plant_Quantity", "Product"):
        (D / dept).mkdir(parents=True, exist_ok=True)

    # 1) Text PDF with a ruled table  (IT)
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 60), "IT Asset Policy", fontsize=18)
    page.insert_text((50, 90), "All laptops must be encrypted. VPN is mandatory for remote work.", fontsize=11)
    rows = [["Asset", "Owner", "Warranty"], ["Laptop", "IT Dept", "3 years"], ["Router", "Network Team", "5 years"]]
    x0, y0, cw, rh = 50, 130, 150, 25
    for r, row in enumerate(rows):
        for c, cell in enumerate(row):
            rect = fitz.Rect(x0 + c * cw, y0 + r * rh, x0 + (c + 1) * cw, y0 + (r + 1) * rh)
            page.draw_rect(rect, color=(0, 0, 0), width=0.8)
            page.insert_text((rect.x0 + 5, rect.y0 + 17), cell, fontsize=11)
    page.insert_text((50, 230), "Contact the helpdesk at extension 4455 for support.", fontsize=11)
    doc.save(D / "IT" / "it_asset_policy.pdf")

    # 2) Scanned (image-only) PDF  (HR)
    img = text_image(["HR Leave Policy", "Employees receive 24 days annual leave.", "Sick leave: 12 days per year."])
    img_path = D / "HR" / "_tmp_scan.png"
    img.save(img_path)
    sdoc = fitz.open()
    p = sdoc.new_page(width=img.width, height=img.height)
    p.insert_image(p.rect, filename=str(img_path))
    sdoc.save(D / "HR" / "leave_policy_scanned.pdf")
    img_path.unlink()

    # 3) DOCX with headings + table  (Product)
    d = Document()
    d.add_heading("Product Catalogue", 1)
    d.add_heading("Pumps", 2)
    d.add_paragraph("Our centrifugal pumps are rated for industrial use.")
    t = d.add_table(rows=3, cols=3)
    for r, row in enumerate([["Model", "Flow (L/min)", "Price (INR)"], ["CP-100", "120", "45000"], ["CP-200", "250", "78000"]]):
        for c, v in enumerate(row):
            t.cell(r, c).text = v
    d.add_paragraph("All pumps carry a 2-year warranty.")
    d.save(D / "Product" / "product_catalogue.docx")

    # 4) CSV  (Plant_Quantity)
    pd.DataFrame({
        "Plant": ["Pune", "Chennai", "Nagpur"],
        "Product": ["CP-100", "CP-200", "CP-100"],
        "Quantity": [1200, 850, 430],
        "Month": ["2026-10", "2026-10", "2026-10"],
    }).to_csv(D / "Plant_Quantity" / "plant_output_oct.csv", index=False)

    # 5) Image  (IT)
    text_image(["Server Room Access", "Badge required. Door code changes monthly."]).save(D / "IT" / "server_room_notice.png")
    print("Samples written to", D.resolve())


if __name__ == "__main__":
    main()
    