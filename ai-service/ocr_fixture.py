"""Synthetic scanned page generator shared by unit tests and the private Compose check."""
import re
import shutil
import subprocess
from io import BytesIO
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject


def scanned_page(tmp_path, language):
    def put_stream(writer, page, content):
        stream = DecodedStreamObject()
        stream.set_data(content)
        page[NameObject("/Contents")] = writer._add_object(stream)

    # Rasterize a synthetic page and embed only the resulting pixels in the upload.
    document = tmp_path / "original.pdf"
    from reportlab.pdfgen.canvas import Canvas

    canvas = Canvas(str(document), pagesize=(600, 400))
    expected = "Parking allowance 70 euros"
    if language == "ara":
        from arabic_reshaper import reshape
        from bidi.algorithm import get_display
        from spreadsheet_pdf import report_font

        expected = "موقف السيارات"
        canvas.setFont(report_font(), 36)
        canvas.drawRightString(560, 245, get_display(reshape("رسوم موقف السيارات سبعون يورو"), base_dir="R"))
    else:
        canvas.setFont("Helvetica", 26)
        canvas.drawString(40, 245, expected)
    canvas.save()
    image = tmp_path / "page"
    renderer = shutil.which("pdftoppm")
    subprocess.run([renderer, "-gray", "-r", "120", "-singlefile", str(document), str(image)], check=True, timeout=10)
    pgm = image.with_suffix(".pgm").read_bytes()
    header = re.match(rb"P5\n(\d+) (\d+)\n255\n", pgm)
    assert header is not None
    width, height = map(int, header.groups())
    pixels = DecodedStreamObject()
    pixels.set_data(pgm[header.end():])
    pixels.update({
        NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Image"),
        NameObject("/ColorSpace"): NameObject("/DeviceGray"), NameObject("/BitsPerComponent"): NumberObject(8),
        NameObject("/Width"): NumberObject(width), NameObject("/Height"): NumberObject(height),
    })
    raster = PdfWriter()
    page = raster.add_blank_page(width=600, height=400)
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/XObject"): DictionaryObject({NameObject("/Scan"): raster._add_object(pixels)}),
    })
    put_stream(raster, page, b"q 600 0 0 400 0 0 cm /Scan Do Q")
    upload = BytesIO()
    raster.write(upload)
    return upload.getvalue(), expected
