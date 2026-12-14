# mh_builder_web — imagen ligera para Render (plan free).
# Solo runtime: sin scrapers (beautifulsoup4), sin tests, sin data/images.
# La BD SQLite (solo lectura) viaja dentro de la imagen.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    LOCAL_IMAGES=0

WORKDIR /app

COPY requirements-runtime.txt .
RUN pip install --no-cache-dir -r requirements-runtime.txt

COPY backend ./backend
COPY frontend ./frontend
COPY data/mh_builder.sqlite3 ./data/mh_builder.sqlite3

# data/images y data/cache existen vacías: /thumb guarda miniaturas en
# data/images/thumbs (efímero en Render, se regeneran solas).
RUN mkdir -p data/images data/cache \
    && useradd --create-home appuser \
    && chown -R appuser:appuser /app
USER appuser

# Render inyecta PORT; en local vale 8000.
EXPOSE 8000
CMD ["sh", "-c", "uvicorn backend.app:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
