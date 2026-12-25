"""OCR for pages with no extractable text using local, explicitly configured tools."""
import os
from pathlib import Path
import subprocess
import time
from tempfile import TemporaryDirectory, TemporaryFile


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

    # All pages and both native tools share the parent worker's monotonic deadline.
    deadline = float(os.environ.get("PARSER_DEADLINE", time.monotonic() + 35))

    def run(command: list[str], timeout: int) -> bytes:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise OcrError("OCR exceeded the document time limit.")
        try:
            # Deliberately inherit the worker session and process group.
            # Native output shares the bounded job scratch space and inherited
            # per-file limit. Never accumulate stderr or an unbounded pipe.
            with TemporaryFile() as output:
                subprocess.run(command, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL,
                               timeout=min(timeout, remaining), check=True,
                               env={**os.environ, "OMP_THREAD_LIMIT": "1"},
                               creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
                if output.tell() > 4 * 600_000:
                    raise OcrError("OCR result exceeds the text limit.")
                output.seek(0)
                return output.read(4 * 600_000)
        except (OSError, subprocess.SubprocessError) as exc:
            raise OcrError("OCR could not complete. Check the OCR installation or pre-process the PDF.") from exc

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
            if sum(map(len, result.values())) > 600_000:
                raise OcrError("OCR result exceeds the text limit.")
    return result
