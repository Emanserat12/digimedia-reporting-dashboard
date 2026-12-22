# Production image for Google Cloud Run (or any container host). See DEPLOYMENT.md.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

# The PDF export prints with headless Chromium: Playwright installs the build matching its driver
# (plus system libraries and fonts) as root, into a folder the non-root user can read.
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
# Playwright's own driver is a Node binary that needs libatomic, which the slim image lacks: it
# must be present before `playwright install` can even start (and stays for the export at run time).
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
    && playwright install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/* \
    && chmod -R a+rX /ms-playwright

COPY app ./app
COPY config ./config

# Never run as root.
RUN useradd --create-home --uid 10001 appuser
USER appuser

# Interactive API docs off; everything else comes from DASH_* environment variables at deploy time.
ENV DASH_ENVIRONMENT=production \
    PORT=8080 \
    DASH_CHROMIUM_SANDBOX=false
# Chromium's own sandbox needs privileges this container does not (and should not) have; the
# container is the boundary instead: non-root, no capabilities, scripting and network off for the
# printed page (SECURITY.md).
EXPOSE 8080

# Exactly one worker: uploaded reports live in this process's memory, so a second worker would
# not find them. Access logs are off (the platform logs requests itself); no Server header.
CMD exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --workers 1 --no-access-log --no-server-header
