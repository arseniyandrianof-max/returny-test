FROM python:3.12-slim
WORKDIR /app
COPY portal/requirements-host.txt /app/portal/requirements-host.txt
RUN pip install --no-cache-dir -r portal/requirements-host.txt \
    && useradd --create-home --uid 10001 returny \
    && install -d -o returny -g returny /data /releases
COPY portal /app/portal
ENV RETURNY_DB=/data/orders.sqlite3 RETURNY_RELEASE_DIR=/releases PYTHONDONTWRITEBYTECODE=1
USER returny
EXPOSE 8765
CMD ["waitress-serve", "--listen=0.0.0.0:8765", "--threads=12", "--max-request-body-size=32768", "--call", "portal.backend.app:create_app"]
