"""OCR for pages with no extractable text using local, explicitly configured tools."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


class OcrError(ValueError):
    pass


def read_pages(data: bytes, missing: list[int]) -> dict[int, str]:
    renderer = os.getenv("OCR_PDFTOPPM")
    tesseract = os.getenv("OCR_TESSERACT")
    if not missing or not (renderer or tesseract):
        return {}
    if not renderer or not tesseract or not all(Path(tool).is_absolute() for tool in (renderer, tesseract)):
        raise OcrError("OCR requires absolute paths to the PDF renderer and Tesseract.")
    if len(missing) > 8:
        raise OcrError("OCR is limited to eight pages per upload. Split or pre-process the PDF.")

    def run(command: list[str], timeout: int) -> bytes:
        try:
            process = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout,
                                     check=True, env={**os.environ, "OMP_THREAD_LIMIT": "1"},
                                     creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        except (OSError, subprocess.SubprocessError) as exc:
            raise OcrError("OCR could not complete. Check the OCR installation or pre-process the PDF.") from exc
        return process.stdout

    languages = os.getenv("OCR_LANGUAGES", "eng+ara")
    result = {}
    with TemporaryDirectory(prefix="knowledge-ocr-") as directory:
        pdf = Path(directory) / "input.pdf"
        pdf.write_bytes(data)
        image = Path(directory) / "page"
        for number in missing:
            page = str(number)
            image.with_suffix(".png").unlink(missing_ok=True)
            run([renderer, "-f", page, "-l", page, "-scale-to", "1900", "-png", "-singlefile", str(pdf), str(image)], 4)
            result[number] = run([tesseract, str(image.with_suffix(".png")), "stdout", "-l", languages], 6).decode("utf-8").strip()
    return result
