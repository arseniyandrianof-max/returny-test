import base64
from decimal import Decimal, InvalidOperation
import json
from urllib import error, request
from urllib.parse import urlsplit
from uuid import UUID


class Problem(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def valid_uuid(value):
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except ValueError:
        return False


def provider_error():
    return Problem(502, "ЮKassa пока не подтвердила операцию. Повторите проверку этого заказа.")


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class YooKassa:
    def __init__(self, settings):
        self.settings = settings
        self.http = request.build_opener(NoRedirect())

    def call(self, path, payload=None, key=None):
        credentials = f"{self.settings.shop}:{self.settings.secret}".encode()
        headers = {"Authorization": "Basic " + base64.b64encode(credentials).decode()}
        data = None
        if payload is not None:
            headers.update({"Content-Type": "application/json", "Idempotence-Key": key})
            data = json.dumps(payload, ensure_ascii=False).encode()
        req = request.Request("https://api.yookassa.ru/v3/payments" + path, headers=headers, data=data)
        try:
            with self.http.open(req, timeout=15) as response:
                return json.loads(response.read(512_000))
        except (error.URLError, ValueError, OSError) as exc:
            raise provider_error() from exc

    def create(self, order, email):
        amount = {"value": order["amount"], "currency": "RUB"}
        description = "Доступ к программе returny"
        payload = {"amount": amount, "capture": True, "description": description,
                   "metadata": {"returny_order": order["id"]},
                   "confirmation": {"type": "redirect", "return_url": order["return_url"]}}
        if order["vat"] is not None:
            payload["receipt"] = {"customer": {"email": email}, "items": [
                {"description": description, "quantity": "1.00", "amount": amount,
                 "vat_code": order["vat"], "payment_mode": "full_payment", "payment_subject": "service"}]}
        return self.call("", payload, order["id"])

    def read(self, payment_id):
        if not valid_uuid(payment_id):
            raise provider_error()
        return self.call("/" + payment_id)


def checked_payment(settings, order, payment, expected_id=None):
    if not isinstance(payment, dict):
        raise provider_error()
    pid = payment.get("id")
    status = payment.get("status")
    metadata = payment.get("metadata")
    recipient = payment.get("recipient")
    if (not valid_uuid(pid) or (expected_id and pid != expected_id)
            or (order["payment_id"] and pid != order["payment_id"])
            or not isinstance(metadata, dict) or metadata.get("returny_order") != order["id"]
            or not isinstance(recipient, dict) or recipient.get("account_id") != settings.shop
            or not isinstance(payment.get("amount"), dict)
            or payment["amount"].get("value") != order["amount"] or payment["amount"].get("currency") != "RUB"
            or payment.get("test") is not (settings.mode == "test")
            or status not in ("pending", "canceled", "succeeded")
            or (status == "succeeded" and payment.get("paid") is not True)):
        raise provider_error()
    refunded = payment.get("refunded_amount")
    if refunded is not None:
        try:
            if not isinstance(refunded, dict) or refunded.get("currency") != "RUB":
                raise provider_error()
            value = Decimal(refunded["value"])
            if not value.is_finite() or not 0 <= value <= Decimal(order["amount"]):
                raise provider_error()
        except (InvalidOperation, KeyError, TypeError):
            raise provider_error() from None
        if status == "succeeded" and value == Decimal(order["amount"]):
            status = "refunded"
    confirmation = payment.get("confirmation")
    url = confirmation.get("confirmation_url") if isinstance(confirmation, dict) else None
    if url:
        if not isinstance(url, str):
            raise provider_error()
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise provider_error()
    return pid, status, url
