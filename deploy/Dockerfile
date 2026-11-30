# Stage 1: Build returny-store from Go source
FROM golang:1.26 AS go-builder
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev && rm -rf /var/lib/apt/lists/*
WORKDIR /build
COPY store-helper/ ./store-helper/
COPY ipatool-fork/ ./ipatool-fork/
WORKDIR /build/store-helper
RUN sed -i 's|/opt/ipatool-fork|/build/ipatool-fork|' go.mod \
    && CGO_ENABLED=1 go build -trimpath -ldflags='-s -w' -o /returny-store .

# Stage 2: Python application
FROM python:3.12-slim
WORKDIR /app

COPY portal/requirements-host.txt /app/portal/requirements-host.txt
RUN pip install --no-cache-dir -r portal/requirements-host.txt \
    && useradd --create-home --uid 10001 returny \
    && install -d -o returny -g returny /data /releases

COPY --from=go-builder /returny-store /usr/local/bin/returny-store
COPY portal /app/portal

ENV RETURNY_DB=/data/orders.sqlite3 \
    RETURNY_RELEASE_DIR=/releases \
    RETURNY_STORE_BIN=/usr/local/bin/returny-store \
    PYTHONDONTWRITEBYTECODE=1

USER returny
EXPOSE 8765

CMD ["waitress-serve", "--listen=0.0.0.0:8765", "--threads=12", \
     "--max-request-body-size=32768", "--call", "portal.backend.app:create_app"]
