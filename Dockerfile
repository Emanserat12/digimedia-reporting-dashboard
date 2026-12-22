# One image for Google Cloud Run: the dashboard, built here, and the API that also serves it, so
# page and API share one address behind Identity-Aware Proxy. See DEPLOYMENT.md.
# Build context is the project root; .dockerignore and .gcloudignore let only frontend/ and
# backend/ in, never the client exports.

FROM node:22-slim AS dashboard
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1     PYTHONUNBUFFERED=1     PIP_NO_CACHE_DIR=1     PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY backend/requirements.txt .
RUN pip install -r requirements.txt

# The PDF export prints with headless Chromium. Playwright installs the build that matches its
# driver, plus the system libraries and fonts it needs (as root, into a shared folder).
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
# Playwright's own driver is a Node binary that needs libatomic, which the slim image lacks: it
# must be present before `playwright install` can even start (and stays for the export at run time).
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
    && playwright install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/* \
    && chmod -R a+rX /ms-playwright

COPY backend/app ./app
COPY backend/config ./config
COPY --from=dashboard /build/dist ./static

# Never run as root.
RUN useradd --create-home --uid 10001 appuser
USER appuser

# Production mode (API docs off), the dashboard served from /app/static, and no other site may
# call the API. Deployment-specific settings come from --env-vars-file (deploy/cloudrun/).
ENV DASH_ENVIRONMENT=production     DASH_STATIC_DIR=/app/static     DASH_CORS_ORIGINS=[]     PORT=8080
# Chromium's own sandbox needs kernel features Cloud Run's sandbox does not offer, so it is off here:
# the container is the boundary (non-root, scripting and network disabled for the page; SECURITY.md).
ENV DASH_CHROMIUM_SANDBOX=false
EXPOSE 8080

# Exactly one worker: uploaded reports live in this process's memory.
CMD exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --workers 1 --no-access-log --no-server-header
