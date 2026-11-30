# Imagen única para los procesos `api` y `worker` de la plataforma.
#
# En esta fase solo instala el extra `platform`: el worker todavía no ejecuta
# el pipeline de importación. En la fase 2 se suman las dependencias de
# requirements.txt.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Primero solo los metadatos, para cachear la capa de dependencias.
COPY pyproject.toml ./
RUN mkdir -p apps packages core \
    && touch apps/__init__.py packages/__init__.py core/__init__.py \
    && pip install ".[platform]" \
    && pip uninstall -y sedici-bulk-platform \
    && rm -rf apps packages core

# El código real se monta por bind-mount en desarrollo (ver docker-compose.platform.yml).
COPY apps ./apps
COPY packages ./packages
COPY alembic.ini ./

RUN useradd --create-home --uid 1000 app && chown -R app /app
USER app

EXPOSE 8000
CMD ["uvicorn", "apps.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
