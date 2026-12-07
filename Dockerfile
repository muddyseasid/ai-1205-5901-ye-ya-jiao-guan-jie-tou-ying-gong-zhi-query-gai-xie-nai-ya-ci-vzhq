FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    HOSE_DB_PATH=/app/var/hose_query.db

WORKDIR /app

COPY pyproject.toml requirements.txt README.md ./
COPY configs ./configs
COPY sample_data ./sample_data
COPY src ./src
COPY docs ./docs
COPY tests ./tests

RUN mkdir -p /app/var

EXPOSE 8000

CMD ["python3", "-m", "hydraulic_hose_query.server", "--host", "0.0.0.0", "--port", "8000"]
