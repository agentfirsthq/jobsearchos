FROM node:22-alpine AS web
WORKDIR /src/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim AS python
WORKDIR /app
ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml uv.lock ./
COPY packages/core/pyproject.toml ./packages/core/
COPY packages/core/src ./packages/core/src
COPY packages/match/pyproject.toml ./packages/match/
COPY packages/match/src ./packages/match/src
COPY packages/hunt/pyproject.toml ./packages/hunt/
COPY packages/hunt/src ./packages/hunt/src
COPY app/pyproject.toml ./app/
COPY app/src ./app/src
COPY config/*.example.* ./config/
RUN uv sync --frozen --no-dev --no-editable --package jobsearchos

FROM debian:bookworm-slim AS typst
ARG TARGETARCH
RUN set -eux; \
    case "$TARGETARCH" in \
        amd64) name=typst-x86_64-unknown-linux-musl; sha=a6d077d0a95eed5a2eba715b2dae06be954f624ccbf85758a03f389ded33118c ;; \
        arm64) name=typst-aarch64-unknown-linux-musl; sha=5aa8d74a3d906e60ea12a66ac2f37f8eef1b14cbad7182a745e393a10c23dcee ;; \
        *) echo "unsupported architecture: $TARGETARCH" >&2; exit 1 ;; \
    esac; \
    apt-get update; \
    apt-get install -y --no-install-recommends ca-certificates curl xz-utils; \
    rm -rf /var/lib/apt/lists/*; \
    curl -fsSL -o /tmp/typst.tar.xz "https://github.com/typst/typst/releases/download/v0.15.1/${name}.tar.xz"; \
    echo "${sha}  /tmp/typst.tar.xz" | sha256sum -c -; \
    mkdir -p /out; \
    tar -xJf /tmp/typst.tar.xz -C /out --strip-components=1

FROM python:3.13-slim AS runtime
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1
WORKDIR /app
COPY --from=python /app/.venv /app/.venv
COPY --from=web /src/web/dist /app/web/dist
COPY config/config.example.yaml config/trawl.example.yaml config/profile.example.yaml config/profile.example.md config/resume.example.md /app/config/
COPY --from=typst /out/typst /usr/local/bin/typst
EXPOSE 8790
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8790/api/meta', timeout=3)"]
CMD ["jso", "serve", "--host", "0.0.0.0"]
