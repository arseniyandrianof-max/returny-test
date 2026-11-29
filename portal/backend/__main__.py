from socketserver import ThreadingMixIn
from urllib.parse import urlsplit
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

from .app import create_app


class LocalServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(30)
        return connection, address


class QuietHandler(WSGIRequestHandler):
    def log_request(self, code="-", size="-"):
        pass  # File tickets and query strings must stay out of access logs.


def main():
    app = create_app()
    url = urlsplit(app.store.cfg.origin)
    port = url.port if app.store.cfg.mode == "demo" and url.port else 8765
    print(f"returny · {app.store.cfg.mode} · {app.store.cfg.origin}", flush=True)
    with make_server("127.0.0.1", port, app, server_class=LocalServer, handler_class=QuietHandler) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
