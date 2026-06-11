FROM python:3.11-slim

WORKDIR /app

COPY pyproject.toml requirements*.txt ./
RUN pip install --no-cache-dir -e .

COPY worker/ worker/

CMD python worker/worker.py
