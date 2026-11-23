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
ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml ./
COPY economic_capital/ ./economic_capital/
RUN pip install --no-cache-dir ".[dashboard]"
CMD ["python", "-m", "uvicorn", "economic_capital.dashboard_api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8001"]
