FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

COPY scraper.py fastapi_runner.py tls_workaround.py isrg_root_yr.pem ./

ENV PORT=8080
EXPOSE 8080

CMD ["uvicorn", "fastapi_runner:app", "--host", "0.0.0.0", "--port", "8080"]
