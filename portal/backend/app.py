import io
import json
import logging
import mimetypes
from http import HTTPStatus
import re
from urllib.parse import parse_qs, urlsplit
from wsgiref.util import FileWrapper

from .config import LOOPBACK, STATIC, Settings
from .orders import Store
from .payments import Problem
from .online import OnlineManager
from .licensing import LicenseStore


PAGES = {"/": "index.html", "/index.html": "index.html", "/mini": "mini.html",
         "/mini.html": "mini.html", "/order": "order.html", "/order.html": "order.html",
         "/admin": "admin.html", "/admin.html": "admin.html", "/help.html": "help.html",
         "/iphone": "iphone.html", "/iphone.html": "iphone.html",
         "/credits": "credits.html", "/credits.html": "credits.html"}


def json_body(env):
    if env.get("CONTENT_TYPE", "").split(";")[0].lower() != "application/json":
        raise Problem(415, "Используйте формат JSON.")
    try:
        size = int(env.get("CONTENT_LENGTH") or 0)
        if not 0 < size <= 32768:
            raise Problem(413, "Недопустимый размер запроса.")
        data = json.loads(env["wsgi.input"].read(size))
    except (ValueError, UnicodeError, RecursionError):
        raise Problem(400, "Не удалось прочитать запрос.") from None
    if not isinstance(data, dict):
        raise Problem(400, "Проверьте поля запроса.")
    return data


def json_response(value, status=200):
    data = json.dumps(value, ensure_ascii=False).encode()
    return status, [("Content-Type", "application/json; charset=utf-8"), ("Content-Length", str(len(data)))], [data]


def file_response(path, download=False):
    try:
        stream = path.open("rb")
    except FileNotFoundError as exc:
        raise Problem(404, "Файл не найден.") from exc
    length = stream.seek(0, io.SEEK_END)
    stream.seek(0)
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    headers = [("Content-Length", str(length)), ("Content-Type", mime)]
    if download:
        safe_name = path.name.encode("ascii", "replace").decode("ascii")
        headers.append(("Content-Disposition", f"attachment; filename=\"" + safe_name + "\""))
    return 200, headers, FileWrapper(stream, 128 * 1024)


class Application:
    def __init__(self, store):
        self.store = store
        self.online = OnlineManager(store.cfg.origin)
        self.licensing = LicenseStore(store.cfg)

    def dispatch(self, env):
        host = env.get("HTTP_HOST", "").lower()
        origin = self.store.cfg.origin
        parsed = urlsplit(origin)
        if host != parsed.netloc.lower():
            raise Problem(400, "Некорректный адрес сайта.")
        client = env.get("REMOTE_ADDR", "")
        if self.store.cfg.mode == "demo" and client not in LOOPBACK:
            raise Problem(403, "Демо доступно только локально.")
        method = env["REQUEST_METHOD"]
        path = env["PATH_INFO"]
        auth = env.get("HTTP_AUTHORIZATION", "")
        token = auth[7:] if auth.startswith("Bearer ") else ""
        if method in {"POST", "PATCH"} and env.get("HTTP_ORIGIN") not in (None, origin):
            raise Problem(403, "Запрос с другого сайта отклонён.")
        if path == "/api/config" and method in ("GET", "HEAD"):
            return json_response(self.store.config())
        if path == "/api/orders" and method == "POST":
            return json_response(self.store.create(token, json_body(env), client))
        if path == "/api/order" and method in ("GET", "HEAD"):
            return json_response(self.store.status(token))
        if path == "/api/demo/confirm" and method == "POST":
            json_body(env)
            return json_response(self.store.demo_confirm(token))
        if path == "/api/download" and method == "POST":
            return json_response(self.store.download(token, json_body(env).get("platform")))
        if path == "/api/yookassa/webhook" and method == "POST":
            self.store.webhook(json_body(env))
            return json_response({"ok": True})
        if path == "/api/admin/orders" or path.startswith("/api/admin/orders/"):
            try:
                self.store.admin(token)
            except Problem:
                self.store.limit("admin:" + client, 12)
                raise
            if path == "/api/admin/orders" and method in ("GET", "HEAD"):
                try:
                    args = parse_qs(env.get("QUERY_STRING", ""), max_num_fields=10)
                except ValueError:
                    raise Problem(400, "Проверьте параметры запроса.") from None
                return json_response(self.store.list_orders(args.get("offset", ["0"])[0]))
            if re.fullmatch(r"/api/admin/orders/[0-9a-f-]{36}", path) and method == "PATCH":
                return json_response(self.store.manage(path.rsplit("/", 1)[1], json_body(env)))
        # --- Licensing API ---
        if path == "/api/license/register" and method == "POST":
            data = json_body(env)
            return json_response(self.licensing.register(
                data.get("email", ""), data.get("fingerprint", ""), client))
        if path == "/api/license/auth" and method == "POST":
            data = json_body(env)
            return json_response(self.licensing.auth(data.get("fingerprint", ""), client))
        if path == "/api/license/balance" and method in ("GET", "HEAD"):
            return json_response(self.licensing.balance(token, client))
        if path == "/api/license/tariffs" and method in ("GET", "HEAD"):
            return json_response(self.licensing.tariffs())
        if path == "/api/license/purchase" and method == "POST":
            data = json_body(env)
            return json_response(self.licensing.purchase(
                token, data.get("tariff_id", ""), data.get("email", ""), client))
        if path == "/api/license/purchase/status" and method in ("GET", "HEAD"):
            try:
                args = parse_qs(env.get("QUERY_STRING", ""), max_num_fields=5)
            except ValueError:
                raise Problem(400, "Проверьте параметры.") from None
            return json_response(self.licensing.purchase_status(
                token, args.get("order", [""])[0]))
        if path == "/api/license/spend" and method == "POST":
            data = json_body(env)
            return json_response(self.licensing.spend(
                token, data.get("fingerprint", ""),
                data.get("app_id", ""), data.get("app_name", ""), client))
        if path == "/api/license/webhook" and method == "POST":
            self.licensing.credit_webhook(json_body(env))
            return json_response({"ok": True})
        # --- Admin licensing ---
        if path.startswith("/api/admin/license/"):
            try:
                self.store.admin(token)
            except Problem:
                self.store.limit("admin:" + client, 12)
                raise
            if path == "/api/admin/license/tariffs" and method in ("GET", "HEAD"):
                return json_response(self.licensing.admin_tariffs())
            if path == "/api/admin/license/tariffs" and method == "POST":
                return json_response(self.licensing.admin_create_tariff(json_body(env)))
            if re.fullmatch(r"/api/admin/license/tariffs/[a-z0-9-]{1,40}", path) and method == "PATCH":
                return json_response(self.licensing.admin_update_tariff(
                    path.rsplit("/", 1)[1], json_body(env)))
            if path == "/api/admin/license/accounts" and method in ("GET", "HEAD"):
                try:
                    args = parse_qs(env.get("QUERY_STRING", ""), max_num_fields=5)
                except ValueError:
                    raise Problem(400, "Проверьте параметры.") from None
                return json_response(self.licensing.admin_accounts(
                    args.get("offset", ["0"])[0]))
            if re.fullmatch(r"/api/admin/license/accounts/[0-9a-f-]{36}", path) and method == "PATCH":
                return json_response(self.licensing.admin_update_account(
                    path.rsplit("/", 1)[1], json_body(env)))
        # --- Online (phone) flow ---
        if path == "/api/online/session" and method == "POST":
            json_body(env)
            return json_response(self.online.create_session(client))
        if path == "/api/online/login" and method == "POST":
            data = json_body(env)
            return json_response(self.online.login(token, data.get("account", ""), data.get("password", "")))
        if path == "/api/online/code" and method == "POST":
            data = json_body(env)
            return json_response(self.online.verify(token, data.get("code", "")))
        if path == "/api/online/probe" and method == "POST":
            data = json_body(env)
            return json_response(self.online.probe(token, data.get("id", "")))
        if path == "/api/online/download" and method == "POST":
            data = json_body(env)
            return json_response(self.online.download(token, data.get("id", ""), data.get("title", "app")))
        if re.fullmatch(r"/api/online/manifest/[A-Za-z0-9_-]{43}", path) and method in ("GET", "HEAD"):
            dt = path.rsplit("/", 1)[1]
            xml = self.online.manifest(dt).encode()
            return 200, [("Content-Type", "text/xml; charset=utf-8"), ("Content-Length", str(len(xml)))], [xml]
        if re.fullmatch(r"/api/online/ipa/[A-Za-z0-9_-]{43}", path) and method in ("GET", "HEAD"):
            dt = path.rsplit("/", 1)[1]
            return file_response(self.online.ipa_file(dt), download=True)
        if path == "/api/online/close" and method == "POST":
            self.online.close_session(token)
            return json_response({"ok": True})
        if re.fullmatch(r"/files/[A-Za-z0-9_-]{43}", path) and method in ("GET", "HEAD"):
            return file_response(self.store.redeem(path.rsplit("/", 1)[1]), download=True)
        if method in {"GET", "HEAD"}:
            if path in PAGES:
                return file_response(STATIC / PAGES[path])
            if re.fullmatch(r"/assets/[-a-zA-Z0-9._/]+", path):
                assets = (STATIC / "assets").resolve()
                target = (STATIC / path.lstrip("/")).resolve()
                if target.is_relative_to(assets) and target.is_file():
                    return file_response(target)
        raise Problem(404, "Страница не найдена.")

    def __call__(self, env, start_response):
        try:
            status, headers, body = self.dispatch(env)
        except Problem as exc:
            status, headers, body = json_response({"error": str(exc)}, exc.status)
        except Exception as exc:
            # Avoid serialising request bodies, access tickets, payment URLs or provider credentials.
            logging.error("returny portal: %s at request operation", type(exc).__name__)
            status, headers, body = json_response({"error": "Временная ошибка сервера. Повторите запрос."}, 500)
        mini = PAGES.get(env["PATH_INFO"]) == "mini.html"
        scripts = "'self' https://telegram.org" if mini else "'self'"
        frames = "https://web.telegram.org https://*.telegram.org" if mini else "'none'"
        headers.extend([("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                        ("Referrer-Policy", "no-referrer"), ("Content-Security-Policy",
                         f"default-src 'self'; script-src {scripts}; connect-src 'self'; img-src 'self' data:; "
                         f"style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; frame-ancestors {frames}; "
                         "object-src 'none'; base-uri 'none'; form-action 'self'")])
        if not mini:
            headers.append(("X-Frame-Options", "DENY"))
        if env["REQUEST_METHOD"] == "HEAD":
            if hasattr(body, "close"):
                body.close()
            body = []
        start_response(f"{status} {HTTPStatus(status).phrase}", headers)
        return body


def create_app():
    return Application(Store(Settings.load()))
