# Production image for Google Cloud Run (or any container host). See DEPLOYMENT.md.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY config ./config

# Never run as root.
RUN useradd --create-home --uid 10001 appuser
USER appuser

# Interactive API docs off; everything else comes from DASH_* environment variables at deploy time.
ENV DASH_ENVIRONMENT=production \
    PORT=8080
EXPOSE 8080

# Exactly one worker: uploaded reports live in this process's memory, so a second worker would
# not find them. Access logs are off (the platform logs requests itself); no Server header.
CMD exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --workers 1 --no-access-log --no-server-header
