FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PROOFFORGE_HOST=0.0.0.0 \
    PROOFFORGE_PORT=5000

RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py config.py main.py server.py pytest.ini run_manifest.json ./
COPY config/ ./config/
COPY src/ ./src/
COPY prompts/ ./prompts/
COPY tests/ ./tests/
COPY generated_tasks/ ./generated_tasks/
COPY validation_results/ ./validation_results/
COPY ledger/ ./ledger/
COPY logs/ ./logs/
COPY reports/ ./reports/

RUN mkdir -p /app/data /app/repos

EXPOSE 5000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -fsS http://127.0.0.1:5000/api/health || exit 1

CMD ["python", "server.py"]
