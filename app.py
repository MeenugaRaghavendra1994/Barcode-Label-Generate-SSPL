# app.py
import io
import os
import zipfile
import tempfile

import pandas as pd
import streamlit as st

import barcode
from barcode.writer import ImageWriter
from PIL import Image, ImageDraw, ImageFont

from reportlab.pdfgen import canvas
from reportlab.graphics.barcode import code128
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm


# ---------- Core generators ----------
def generate_barcode_image_file(code: str, tmp_dir: str) -> str:
    """Create a CODE128 barcode PNG on disk (via python-barcode) and return its path."""
    ean = barcode.get("code128", str(code), writer=ImageWriter())
    base_path = os.path.join(tmp_dir, str(code))
    final_path = ean.save(base_path)  # returns full path with extension
    return final_path  # e.g., .../123456.png


def _get_text_size(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont):
    if hasattr(draw, "textbbox"):
        l, t, r, b = draw.textbbox((0, 0), text, font=font)
        return r - l, b - t
    try:
        return draw.textsize(text, font=font)
    except Exception:
        mask = font.getmask(text)
        return mask.size


def create_single_png(barcode_file: str, product_name: str, code: str) -> bytes:
    """Create a label-like PNG (bars + name) and return bytes."""
    barcode_img = Image.open(barcode_file).convert("RGBA")

    # Resize barcode to a reasonable size for on-screen preview / PNG download
    target_w_px = 240
    target_barcode_h_px = 150
    bw, bh = barcode_img.size
    scale = min(target_w_px / bw, target_barcode_h_px / bh)
    new_w = max(1, int(bw * scale))
    new_h = max(1, int(bh * scale))
    barcode_resized = barcode_img.resize((new_w, new_h), Image.LANCZOS)

    text_area_h = 60
    canvas_w = target_w_px
    canvas_h = new_h + text_area_h + 10
    canvas_img = Image.new("RGBA", (canvas_w, canvas_h), (255, 255, 255, 255))

    paste_x = (canvas_w - new_w) // 2
    paste_y = 6
    canvas_img.paste(barcode_resized, (paste_x, paste_y), barcode_resized)

    draw = ImageDraw.Draw(canvas_img)
    try:
        font = ImageFont.truetype("arial.ttf", 18)
    except Exception:
        font = ImageFont.load_default()

    # Simple wrapping for product name
    max_text_width = canvas_w - 8
    words = str(product_name).strip().split()
    lines = []
    if not words:
        lines = [""]
    else:
        cur = words[0]
        for w in words[1:]:
            test = cur + " " + w
            w_px, _ = _get_text_size(draw, test, font)
            if w_px <= max_text_width:
                cur = test
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)

    line_h = _get_text_size(draw, "Ay", font)[1]
    start_y = paste_y + new_h + 6
    for i, line in enumerate(lines):
        w_px, _ = _get_text_size(draw, line, font)
        x = (canvas_w - w_px) // 2
        y = start_y + i * (line_h + 2)
        draw.text((x, y), line, fill=(0, 0, 0), font=font)

    out = canvas_img.convert("RGB")
    buf = io.BytesIO()
    out.save(buf, "PNG")
    buf.seek(0)
    return buf.getvalue()


def save_barcode_pdf(code: str, product_name: str, pdf_size: str,
                     bar_height_mm: float = 12.0, bar_width_pt: float = 0.4) -> bytes:
    """
    Create a crisp vector PDF label.
    pdf_size: 'A4' or '50x25mm'
    """
    if pdf_size == "50×25 mm":
        page_w, page_h = 50 * mm, 25 * mm
        # position
        top_margin = 3 * mm
        hr_code_gap = 2 * mm
        name_gap = 3 * mm
    else:
        page_w, page_h = A4
        top_margin = 40
        hr_code_gap = 10
        name_gap = 16

    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=(page_w, page_h))

    barcode_obj = code128.Code128(str(code), barHeight=bar_height_mm * mm, barWidth=bar_width_pt)
    bw = barcode_obj.width
    bh = barcode_obj.height

    x = (page_w - bw) / 2
    y = page_h - bh - top_margin
    barcode_obj.drawOn(c, x, y)

    # Human-readable code
    c.setFont("Helvetica", 8 if pdf_size == "50×25 mm" else 12)
    c.drawCentredString(page_w / 2, y - hr_code_gap, str(code))

    # Product name
    c.setFont("Helvetica", 7 if pdf_size == "50×25 mm" else 12)
    c.drawCentredString(page_w / 2, y - hr_code_gap - name_gap, str(product_name))

    c.save()
    out.seek(0)
    return out.getvalue()


# ---------- Streamlit UI ----------
st.set_page_config(page_title="Barcode Label Generator", page_icon="📦", layout="centered")
st.title("📦 Barcode Label Generator")

st.write("Upload an **Excel or CSV** with columns **Barcode** and **ProductName** to generate PNGs and PDFs.")

uploaded = st.file_uploader("Choose file", type=["xlsx", "csv"])

col1, col2 = st.columns(2)
pdf_size = col1.radio("PDF page size", ["50×25 mm", "A4"], index=0)
bar_height = col2.slider("Bar height (mm)", 8.0, 20.0, 12.0, 0.5)
bar_width = st.slider("Bar width (pt)", 0.2, 1.6, 0.4, 0.1)

if uploaded:
    # Read data
    if uploaded.name.lower().endswith(".xlsx"):
        df = pd.read_excel(uploaded)
    else:
        df = pd.read_csv(uploaded)

    if not {"Barcode", "ProductName"}.issubset(df.columns):
        st.error("File must contain columns: **Barcode**, **ProductName**")
    else:
        st.success(f"Loaded {len(df)} rows.")
        if st.button("Generate labels"):
            with st.spinner("Generating…"):
                png_zip = io.BytesIO()
                pdf_zip = io.BytesIO()
                with zipfile.ZipFile(png_zip, "w") as zp_png, zipfile.ZipFile(pdf_zip, "w") as zp_pdf:
                    with tempfile.TemporaryDirectory() as tmp:
                        for _, row in df.iterrows():
                            code = str(row["Barcode"])
                            name = "" if pd.isna(row["ProductName"]) else str(row["ProductName"])

                            # raw barcode PNG file (temporary)
                            raw_path = generate_barcode_image_file(code, tmp)

                            # composed PNG (bars + name)
                            png_bytes = create_single_png(raw_path, name, code)
                            zp_png.writestr(f"{code}.png", png_bytes)

                            # vector PDF (label)
                            pdf_bytes = save_barcode_pdf(code, name, pdf_size, bar_height, bar_width)
                            zp_pdf.writestr(f"{code}.pdf", pdf_bytes)

                png_zip.seek(0)
                pdf_zip.seek(0)
            st.download_button("⬇ Download PNGs (ZIP)", png_zip, "barcodes_png.zip", "application/zip")
            st.download_button("⬇ Download PDFs (ZIP)", pdf_zip, "barcodes_pdf.zip", "application/zip")

st.caption("Tip: When printing on a thermal printer, set **Scale 100%**, **no fit-to-page**, and correct page size.")
