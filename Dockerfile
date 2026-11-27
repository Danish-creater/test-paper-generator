FROM python:3.12-slim

# OCR engine (English + Hindi) and PDF -> image conversion
RUN apt-get update && apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-eng tesseract-ocr-hin poppler-utils libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt gunicorn

COPY . .
ENV PYTHONUNBUFFERED=1 OMP_THREAD_LIMIT=1
# Render provides $PORT. One worker keeps memory under the free plan's 512 MB; threads handle concurrency.
CMD gunicorn app:app --bind 0.0.0.0:${PORT:-10000} --workers 1 --threads 4 --timeout 180
