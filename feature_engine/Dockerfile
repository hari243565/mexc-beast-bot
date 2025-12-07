FROM python:3.11-slim
WORKDIR /opt/mexc/feature_engine
COPY feature_engine.py .
RUN pip install --no-cache-dir redis aiohttp
USER 1000:1000
CMD ["python3", "/opt/mexc/feature_engine/feature_engine.py"]
