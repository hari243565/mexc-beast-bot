FROM python:3.11-slim
WORKDIR /opt/mexc/regime_engine
COPY . .
# Install minimal build tools and required Python libs (explicit)
RUN apt-get update -y && apt-get install -y build-essential --no-install-recommends && rm -rf /var/lib/apt/lists/*
# Install python deps (pydantic + numeric + redis + aiohttp + scikit-learn)
RUN pip install --no-cache-dir "pydantic>=2.0" redis aiohttp numpy scikit-learn
USER 1000:1000
CMD ["python3", "/opt/mexc/regime_engine/regime_engine.py"]
