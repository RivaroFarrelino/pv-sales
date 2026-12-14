FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 5090

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5090/health', timeout=4)" || exit 1

CMD ["gunicorn", "-w", "2", "-b", "0.0.0.0:5090", "--access-logfile", "-", "--error-logfile", "-", "app:app"]