FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY data_sources.py deidentify.py farmer_memory.py \
     llm.py main.py metrics_log.py model_registry.py session.py stt.py tts.py ./

# Bundle TNAU/ICAR verified advice — loaded at startup for hallucination-free fallback
COPY data/ ./data/

ENV PORT=8080
EXPOSE 8080

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8080"]
