FROM python:3.11-slim
WORKDIR /opt/mexc/orchestrator
COPY . .
RUN apt-get update -y && apt-get install -y --no-install-recommends build-essential && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir redis aiohttp pydantic numpy scikit-learn
USER 1000:1000
CMD ["python3", "/opt/mexc/orchestrator/orchestrator.py"]
