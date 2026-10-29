# syntax=docker/dockerfile:1

# 1. CSS (Tailwind) and vendored JS/fonts
FROM node:24-alpine AS assets
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci
COPY scripts ./scripts
COPY frontend ./frontend
COPY templates ./templates
COPY apps ./apps
COPY static ./static
RUN npm run build

# 2. Compiled translations
FROM alpine:3.22 AS messages
RUN apk add --no-cache gettext
COPY locale /locale
RUN for f in $(find /locale -name '*.po'); do msgfmt --check -o "${f%.po}.mo" "$f" || exit 1; done

# 3. Application
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"
RUN pip install --no-cache-dir uv==0.12.5

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY . .
COPY --from=assets /src/static/dist ./static/dist
COPY --from=assets /src/static/vendor ./static/vendor
COPY --from=messages /locale ./locale

RUN useradd --system --uid 1000 --home /app app \
    && mkdir -p /srv/static /srv/media \
    && chown -R app:app /srv \
    && chmod +x deploy/entrypoint.sh
USER app

EXPOSE 8000
ENTRYPOINT ["deploy/entrypoint.sh"]
