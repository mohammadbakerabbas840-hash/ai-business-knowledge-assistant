FROM python:3.14-slim AS runtime
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates fonts-dejavu-core poppler-utils tesseract-ocr tesseract-ocr-eng tesseract-ocr-ara \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.lock.txt .
RUN pip install --no-cache-dir -r requirements.lock.txt
# Docker initializes fresh named volumes from either image, regardless of creation order.
RUN install -d -o 12001 -g 12003 -m 0750 /run/knowledge-parser
RUN python -c "import ctypes; ctypes.CDLL('libseccomp.so.2')"
ENV PYTHONDONTWRITEBYTECODE=1

FROM runtime AS parser
COPY parser_server.py parser_socket.py parser_api.py parser_invocation.py parser_process.py parser_limits.py parser_sheet.py parser_worker.py parser_sandbox.py documents.py ocr.py retrieval.py evidence.py spreadsheet_analytics.py spreadsheet_pdf.py ./
USER 12001:12001
CMD ["python", "parser_server.py"]

FROM runtime AS ai
RUN install -d -o 12002 -g 12002 -m 0700 /app/data
COPY main.py parser_socket.py readiness_probe.py index_database.py provider_config.py provider_api.py comparison.py documents.py evidence.py report_export.py retrieval.py query_router.py parser_invocation.py parser_process.py parser_limits.py parser_sheet.py parser_worker.py parser_sandbox.py parser_gateway.py spreadsheet_analytics.py spreadsheet_pdf.py malware.py ocr.py ./
USER 12002:12002
CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8001"]
