# syntax=docker/dockerfile:1.19

FROM node:24-bookworm-slim AS frontend
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM nginx:stable-alpine AS dashboard
COPY --from=frontend /app/dist/ /usr/share/nginx/html/
COPY docker/nginx.conf /etc/nginx/conf.d/default.conf

FROM python:3.12-slim-bookworm AS analytics
ENV PYTHONUNBUFFERED=1 ECON_CAP_DEAL_REFERENCE=/app/reference_ann.json
WORKDIR /app
COPY pyproject.toml ./
COPY economic_capital/ ./economic_capital/
RUN pip install --no-cache-dir ".[dashboard]"
COPY tests/fixtures/reference_ann.json ./reference_ann.json
CMD ["python", "-m", "uvicorn", "economic_capital.dashboard_api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8001"]

FROM python:3.12-slim-bookworm AS curves
ENV PYTHONUNBUFFERED=1 SE_CHROMEDRIVER=/usr/bin/chromedriver CHROMIUM_FLAGS=--no-sandbox
WORKDIR /srv/curves
RUN sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get -o Acquire::Retries=2 update \
    && apt-get -o Acquire::Retries=2 install -y --no-install-recommends chromium chromium-driver \
    && rm -rf /var/lib/apt/lists/* \
    && ln -s /usr/bin/chromium /usr/local/bin/google-chrome \
    && useradd --create-home --uid 10001 curves
COPY --from=team2 /requirements.txt /requirements-db.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY --from=team2 /alembic.ini ./
COPY --from=team2 --exclude=**/__pycache__ /migrations/ ./migrations/
COPY --from=team2 --exclude=**/__pycache__ --exclude=**/downloads /src/ ./src/
COPY docker/curves-entrypoint.py /usr/local/lib/curves-entrypoint.py
# The Debian launcher resets CHROMIUM_FLAGS before loading its config files.
RUN printf 'CHROMIUM_FLAGS="$CHROMIUM_FLAGS %s"\n' "$CHROMIUM_FLAGS" > /etc/chromium.d/99-container \
    && install -d -o curves -g curves /srv/curves/src/etl/downloads
USER curves
ENTRYPOINT ["python", "/usr/local/lib/curves-entrypoint.py"]
CMD ["sh", "-ec", "alembic upgrade head && exec python -m uvicorn src.api.main:app --host 0.0.0.0 --port 8000"]
