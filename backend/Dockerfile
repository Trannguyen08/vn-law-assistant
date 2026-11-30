FROM python:3.11-slim

WORKDIR /app

# Cài font Unicode tiếng Việt cho xuất PDF (DejaVu / Noto) và công cụ build nhẹ
RUN apt-get update && apt-get install -y --no-install-recommends \
    fonts-dejavu-core \
    libxml2 \
    libxslt1.1 \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY backend/app /app/app
COPY config /app/config

ENV DATA_DIR=/app/data
ENV CONFIG_DIR=/app/config
ENV PYTHONUNBUFFERED=1

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
