FROM python:3.14-slim
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates fonts-dejavu-core poppler-utils tesseract-ocr tesseract-ocr-eng tesseract-ocr-ara \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.lock.txt .
RUN pip install --no-cache-dir -r requirements.lock.txt
COPY main.py index_database.py provider_config.py provider_api.py comparison.py documents.py evidence.py report_export.py retrieval.py query_router.py parser_process.py parser_worker.py parser_api.py parser_gateway.py spreadsheet_analytics.py spreadsheet_pdf.py malware.py ocr.py ./
CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8001"]
