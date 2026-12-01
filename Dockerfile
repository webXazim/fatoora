# syntax=docker/dockerfile:1.7
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_DEFAULT_TIMEOUT=120

WORKDIR /app
COPY requirements /app/requirements
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --upgrade pip --progress-bar off \
    && pip install -r /app/requirements/prod.txt --progress-bar off

RUN addgroup --system --gid 1000 appuser \
    && adduser --system --uid 1000 --ingroup appuser --home /app appuser \
    && mkdir -p /app/staticfiles /app/media \
    && chown -R appuser:appuser /app/staticfiles /app/media

COPY --chown=appuser:appuser . /app
RUN python scripts/prepare-document-media.py
USER 1000:1000
EXPOSE 8000
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "4", "--worker-class", "gthread", "--timeout", "120"]
