# Imagen de la API. Sin datos ni credenciales: los datos se montan (solo lectura) y la clave llega por .env.
FROM python:3.11.10-slim-bookworm

WORKDIR /app
COPY requirements/base.txt requirements/api.txt requirements/
RUN pip install --no-cache-dir -r requirements/api.txt

COPY config/ config/
COPY src/ src/
ENV PYTHONPATH=/app/src \
    NOVADISTRIBUIDORA_ROOT=/app \
    DATOS_DIR=/app/raw_data \
    PYTHONUNBUFFERED=1 \
    GIT_PYTHON_REFRESH=quiet \
    MLFLOW_DISABLE_AGENT_HINT=1

RUN useradd --create-home --uid 1000 app
USER app
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=3)"
CMD ["uvicorn", "novadistribuidora.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
