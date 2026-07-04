# Build from the repo root so the sibling council-db package is in context:
#   docker compose up -d --build        (from frontend/ — compose sets context: ..)
FROM python:3.12-slim

WORKDIR /app

COPY db/pyproject.toml db/pyproject.toml
COPY db/src db/src
COPY frontend/pyproject.toml frontend/pyproject.toml
COPY frontend/src frontend/src

RUN pip install --no-cache-dir ./db ./frontend

EXPOSE 8000

CMD ["uvicorn", "council_frontend.app:app", "--host", "0.0.0.0", "--port", "8000"]
