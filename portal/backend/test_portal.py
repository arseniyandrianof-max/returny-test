"""Small integration suite for checkout, reconciliation, fulfillment and operator permissions."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import base64
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4
from wsgiref.util import setup_testing_defaults

from .app import Application
from .config import PLATFORMS, Settings
from .orders import Store
from .payments import Problem, YooKassa


class Provider:
    def __init__(self):
        self.id = str(uuid4())
        self.response = None
        self.created = []
        self.gets = []

    def create(self, order, email):
        self.created.append(order["id"])
        if self.response is None:
            self.response = {"id": self.id, "status": "pending", "paid": False,
                             "amount": {"value": order["amount"], "currency": "RUB"},
                             "confirmation": {"confirmation_url": "https://yoomoney.ru/checkout"},
                             "metadata": {"returny_order": order["id"]}, "test": True,
                             "recipient": {"account_id": "1234"}}
        return self.response

    def read(self, payment_id):
        self.gets.append(payment_id)
        return self.response


class PortalTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        (self.folder / PLATFORMS["windows"][1]).write_bytes(b"zip-fixture")
        self.admin = str(uuid4())
        self.code = str(uuid4())
        self.provider = Provider()
        self.app = self.start("demo")

    def start(self, mode):
        url = "http://127.0.0.1:8765" if mode == "demo" else "https://example.org"
        cfg = Settings(mode, url, self.folder / (mode + ".db"), self.folder, "299.00", self.admin, "1234", "", None)
        return Application(Store(cfg, self.provider))

    def req(self, method, path, body=None, token="", **extra):
        env = {}
        setup_testing_defaults(env)
        raw = json.dumps(body).encode() if body is not None else b""
        env.update({"REQUEST_METHOD": method, "PATH_INFO": path, "HTTP_HOST": self.app.store.cfg.origin.split("//")[1],
                    "REMOTE_ADDR": "127.0.0.1", "wsgi.input": BytesIO(raw), "CONTENT_TYPE": "application/json",
                    "CONTENT_LENGTH": str(len(raw)), "HTTP_AUTHORIZATION": "Bearer " + token}, **extra)
        result = {}
        def start(status, headers):
            result.update(status=int(status.split()[0]), headers=dict(headers))
        stream = self.app(env, start)
        try:
            data = b"".join(stream)
        finally:
            if hasattr(stream, "close"):
                stream.close()
        return result["status"], json.loads(data) if "application/json" in result["headers"]["Content-Type"] else data

    def checkout(self):
        return self.req("POST", "/api/orders", {"platform": "windows"}, self.code)

    def test_platform_guide_is_available_without_an_order(self):
        status, page = self.req("GET", "/help.html")
        self.assertEqual(status, 200)
        self.assertIn(b'id="windows"', page)
        self.assertIn(b'id="macos"', page)

    def test_demo_full_path(self):
        status, cfg = self.req("GET", "/api/config")
        self.assertEqual((status, cfg["mode"]), (200, "demo"))
        self.assertTrue(cfg["platforms"][0]["available"])
        code, order = self.checkout()
        self.assertEqual((code, order["status"], order["amount"]), (200, "pending", "299.00"))
        self.assertEqual(self.checkout()[1]["id"], order["id"])
        self.assertEqual(self.req("GET", "/api/order", token=order["id"])[0], 404)
        self.assertEqual(self.req("POST", "/api/download", {"platform":"windows"}, self.code)[0], 403)
        self.assertEqual(self.req("POST", "/api/demo/confirm", {}, self.code)[1]["status"], "succeeded")
        ticket = self.req("POST", "/api/download", {"platform":"windows"}, self.code)[1]["url"]
        self.assertEqual(self.req("GET", ticket), (200, b"zip-fixture"))
        self.assertEqual(self.req("GET", ticket)[0], 404)
        self.assertEqual(self.req("GET", "/api/admin/orders", token=self.code)[0], 401)
        adminrow = self.req("GET", "/api/admin/orders", token=self.admin)[1]["orders"][0]
        self.assertEqual(adminrow["service_status"], "new")
        edit = "/api/admin/orders/" + order["id"]
        edited = {"service_status":"done", "note":"Проверен", "revision":adminrow["revision"]}
        self.assertEqual(self.req("PATCH", edit, edited, self.admin), (200, {"ok":True, "revision":1}))
        self.assertEqual(self.req("PATCH", edit, {**edited, "service_status":"new"}, self.admin)[0], 409)
        self.assertEqual(self.req("GET", "/api/order", token=self.code)[1]["service_status"], "done")
        self.assertNotIn("note", self.req("GET", "/api/order", token=self.code)[1])

    def test_guest_catalog_shows_only_checked_examples(self):
        status, cfg = self.req("GET", "/api/config")
        self.assertEqual(status, 200)
        self.assertTrue(cfg["catalog_checked_on"])
        ids = {r["id"] for group in cfg["catalog"] for r in group["releases"]}
        self.assertIn("492224193", ids)
        self.assertNotIn("564177498", ids)

    def test_security_boundaries(self):
        self.assertEqual(self.req("POST", "/api/orders", {"platform":"mac-intel"}, self.code)[0], 503)
        self.assertEqual(self.req("POST", "/api/orders", {"platform":"windows"}, self.code,
                                  HTTP_ORIGIN="https://outside.org")[0], 403)
        self.assertEqual(self.req("GET", "/api/config", HTTP_HOST="outside.org")[0], 400)
        self.assertEqual(self.req("GET", "/api/config", REMOTE_ADDR="203.0.113.1")[0], 403)
        self.assertEqual(self.req("GET", "/assets/../../store-helper/catalog.json")[0], 404)
        self.assertEqual(self.req("POST", "/api/orders", {"platform":[]}, self.code)[0], 400)
        self.assertEqual(self.req("POST", "/api/orders", {"platform":"windows"}, "123")[0], 401)

    def test_concurrent_checkout_and_ticket(self):
        with ThreadPoolExecutor(4) as pool:
            orders = list(pool.map(lambda _: self.checkout(), range(4)))
        self.assertEqual(len({o[1]["id"] for o in orders}), 1)
        self.req("POST", "/api/demo/confirm", {}, self.code)
        url = self.req("POST", "/api/download", {"platform":"windows"}, self.code)[1]["url"]
        with ThreadPoolExecutor(2) as pool:
            statuses = list(pool.map(lambda _: self.req("GET", url)[0], range(2)))
        self.assertEqual(sorted(statuses), [200, 404])

    def test_verified_webhook_and_replays(self):
        self.app = self.start("test")
        self.assertEqual(self.checkout()[0], 200)
        self.assertEqual(self.checkout()[0], 200)
        self.assertEqual(len(self.provider.created), 1)
        self.assertEqual(self.req("POST", "/api/demo/confirm", {}, self.code)[0], 404)
        payment = self.provider.response
        payload = {"event":"payment.succeeded", "object":{"id":self.provider.id, "status":"succeeded", "paid":True}}
        self.assertEqual(self.req("POST", "/api/yookassa/webhook", payload)[0], 200)
        self.assertEqual(self.req("GET", "/api/order", token=self.code)[1]["status"], "pending")
        payment.update(status="succeeded", paid=True)
        for field, value in [("test", False), ("recipient", {}), ("metadata", {}), ("id", str(uuid4())),
                             ("amount", {"value":"1.00","currency":"RUB"}), ("paid", False)]:
            with self.subTest(field=field):
                original = payment[field]
                payment[field] = value
                self.assertEqual(self.req("POST", "/api/yookassa/webhook", payload)[0], 502)
                payment[field] = original
        self.assertEqual(self.req("POST", "/api/yookassa/webhook", payload)[0], 200)
        self.assertEqual(self.req("POST", "/api/yookassa/webhook", payload)[0], 200)
        self.assertEqual(self.req("GET", "/api/order", token=self.code)[1]["status"], "succeeded")

    def test_network_failure_reuses_provider_key(self):
        self.app = self.start("test")
        create = self.provider.create
        def dropped(order, email):
            create(order, email)
            raise Problem(502, "Соединение прервано")
        self.provider.create = dropped
        self.assertEqual(self.checkout()[0], 502)
        self.provider.create = create
        self.assertEqual(self.checkout()[0], 200)
        self.assertEqual(self.provider.created[0], self.provider.created[1])

    def test_refunds_revoke_existing_tickets_even_if_notification_was_lost(self):
        for webhook in (True, False):
            with self.subTest(webhook=webhook):
                self.code = str(uuid4())
                self.provider = Provider()
                self.app = self.start("test")
                self.checkout()
                self.provider.response.update(status="succeeded", paid=True)
                notice = {"event":"payment.succeeded", "object":{"id":self.provider.id}}
                self.req("POST", "/api/yookassa/webhook", notice)
                refund = {"event":"refund.succeeded", "object":{"payment_id":self.provider.id}}
                self.provider.response["refunded_amount"] = {"value":"40.00", "currency":"RUB"}
                self.req("POST", "/api/yookassa/webhook", refund)
                url = self.req("POST", "/api/download", {"platform":"windows"}, self.code)[1]["url"]
                self.provider.response["refunded_amount"]["value"] = "299.00"
                if webhook:
                    self.assertEqual(self.req("POST", "/api/yookassa/webhook", refund)[0], 200)
                    self.assertEqual(self.req("POST", "/api/yookassa/webhook", refund)[0], 200)
                self.assertEqual(self.req("GET", url)[0], 404)
                self.assertEqual(self.req("GET", "/api/order", token=self.code)[1]["status"], "refunded")
                self.assertEqual(self.req("POST", "/api/download", {"platform":"windows"}, self.code)[0], 403)

    def test_rejects_mismatched_credentials_before_provider_request(self):
        base = {"RETURNY_PUBLIC_URL":"https://example.org", "RETURNY_ADMIN_TOKEN":self.admin,
                "YOOKASSA_SHOP_ID":"1234", "RETURNY_PRICE_RUB":"299.00"}
        for mode, prefix in (("live", "test_"), ("test", "live_")):
            with self.subTest(mode=mode), patch.dict("os.environ", {**base, "RETURNY_MODE":mode,
                                 "YOOKASSA_SECRET_KEY":prefix + "unused"}, clear=True):
                with self.assertRaises(ValueError):
                    Settings.load()

    def test_provider_posts_redirect_and_optional_receipt_using_order_as_idempotence_key(self):
        settings = self.start("test").store.cfg
        provider = YooKassa(settings)
        order = {"amount":"299.00", "id":str(uuid4()), "vat":1, "return_url":"https://example.org/order"}
        with patch.object(provider.http, "open", return_value=BytesIO(b'{}')) as send:
            provider.create(order, "check@example.org")
        req = send.call_args.args[0]
        self.assertEqual(req.full_url, "https://api.yookassa.ru/v3/payments")
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(req.get_header("Idempotence-key"), order["id"])
        self.assertEqual(req.get_header("Authorization"), "Basic " + base64.b64encode(b"1234:").decode())
        payload = json.loads(req.data)
        self.assertIs(payload["capture"], True)
        self.assertEqual(payload["confirmation"], {"type":"redirect","return_url":order["return_url"]})
        self.assertEqual(payload["metadata"]["returny_order"], order["id"])
        self.assertEqual(payload["receipt"]["customer"], {"email":"check@example.org"})
        self.assertEqual(payload["receipt"]["items"][0]["amount"], payload["amount"])
        with patch.object(provider.http, "open", return_value=BytesIO(b'{}')) as send:
            provider.create({**order, "vat":None}, "")
        self.assertNotIn("receipt", json.loads(send.call_args.args[0].data))


if __name__ == "__main__":
    unittest.main()
