FROM python:3.11-slim
WORKDIR /opt/mexc/micro_alpha_engine
COPY . .
RUN pip install --no-cache-dir redis aiohttp pydantic numpy
USER 1000:1000
CMD ["python3", "/opt/mexc/micro_alpha_engine/micro_alpha_engine.py"]
