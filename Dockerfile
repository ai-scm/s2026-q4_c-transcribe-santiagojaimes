# Transcriptor local de audio/video con faster-whisper.
# Todo (Python, Whisper, dependencias) vive dentro de la imagen.

FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    # uv: entorno en /opt/venv, usando el Python de la imagen
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/opt/venv/bin:$PATH" \
    # Caché de modelos de Whisper (se monta como volumen en docker-compose)
    HF_HOME=/modelos

# uv, el gestor de entornos y dependencias de Python
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /uvx /bin/

# ffmpeg solo se usa en el comando `validar` para generar archivos largos de
# prueba. La transcripción decodifica con PyAV, que trae sus propias librerías.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 1) Dependencias (capa en caché mientras no cambie uv.lock)
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project

# 2) Código del proyecto: crea los comandos `transcribir` y `validar`
COPY README.md ./
COPY src ./src
COPY tests ./tests
RUN uv sync --frozen --no-editable

# 3) Descarga el modelo durante la construcción para poder transcribir sin
#    internet. Se puede cambiar o dejar vacío:
#    docker compose build --build-arg MODELO_PRECARGADO=large-v3-turbo
ARG MODELO_PRECARGADO=small
RUN if [ -n "$MODELO_PRECARGADO" ]; then \
        python -c "from faster_whisper import download_model; print(download_model('${MODELO_PRECARGADO}'))"; \
    fi

WORKDIR /media

# El contenedor queda en espera; el trabajo se hace con
#   docker exec <contenedor> transcribir /media/archivo.mp4
CMD ["sleep", "infinity"]
