# Hugging Face Spaces (Docker SDK) / any container host
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=7860 \
    HUEFIT_DATA_DIR=/data

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

# /data holds the sqlite job store + mirrored result images
RUN mkdir -p /data
EXPOSE 7860

# Single gunicorn worker keeps the in-process job worker + rate limiter unique
CMD ["gunicorn", "-w", "1", "-k", "gthread", "--threads", "8", "-b", "0.0.0.0:7860", "--timeout", "120", "run:app"]
