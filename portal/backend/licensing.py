"""Credit-based licensing: accounts, tariffs, purchases and activations."""

import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from .payments import Problem, YooKassa, valid_uuid


def _hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _now():
    return int(time.time())


def _day_start():
    t = _now()
    return t - (t % 86400)


DAILY_SPEND_LIMIT = 50
DAILY_PURCHASE_LIMIT = 10
MAX_PURCHASE_RUB = 5000

DEFAULT_TARIFFS = [
    ("1-restore", "1 восстановление", 1, "149.00", 1),
    ("5-restores", "5 восстановлений", 5, "499.00", 2),
    ("unlimited", "Безлимит", -1, "1499.00", 3),
]


class LicenseStore:
    def __init__(self, settings, provider=None):
        self.cfg = settings
        self.provider = provider if provider is not None else YooKassa(settings)
        self._init_db()

    @contextmanager
    def db(self):
        conn = sqlite3.connect(self.cfg.database, timeout=8)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self):
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS accounts (
                    id TEXT PRIMARY KEY,
                    email TEXT NOT NULL,
                    fingerprint_hash TEXT NOT NULL UNIQUE,
                    token_hash TEXT NOT NULL UNIQUE,
                    credits INTEGER NOT NULL DEFAULT 0,
                    unlimited INTEGER NOT NULL DEFAULT 0,
                    frozen INTEGER NOT NULL DEFAULT 0,
                    created INTEGER NOT NULL,
                    last_seen INTEGER NOT NULL,
                    daily_spent INTEGER NOT NULL DEFAULT 0,
                    daily_reset INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS tariffs (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    credits INTEGER NOT NULL,
                    price TEXT NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    sort_order INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS credit_orders (
                    id TEXT PRIMARY KEY,
                    account_id TEXT NOT NULL,
                    tariff_id TEXT NOT NULL,
                    tariff_name TEXT NOT NULL,
                    credits INTEGER NOT NULL,
                    amount TEXT NOT NULL,
                    email TEXT NOT NULL,
                    payment_id TEXT UNIQUE,
                    confirmation_url TEXT,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created INTEGER NOT NULL,
                    confirmed INTEGER,
                    FOREIGN KEY (account_id) REFERENCES accounts(id)
                );
                CREATE TABLE IF NOT EXISTS activations (
                    id TEXT PRIMARY KEY,
                    account_id TEXT NOT NULL,
                    app_id TEXT NOT NULL,
                    app_name TEXT NOT NULL DEFAULT '',
                    created INTEGER NOT NULL,
                    FOREIGN KEY (account_id) REFERENCES accounts(id)
                );
                CREATE INDEX IF NOT EXISTS idx_credit_orders_account
                    ON credit_orders(account_id);
                CREATE INDEX IF NOT EXISTS idx_credit_orders_payment
                    ON credit_orders(payment_id);
                CREATE INDEX IF NOT EXISTS idx_activations_account
                    ON activations(account_id);
                CREATE TABLE IF NOT EXISTS limits (
                    key TEXT PRIMARY KEY,
                    hits INTEGER NOT NULL DEFAULT 0,
                    expires INTEGER NOT NULL
                );
            """)
            existing = {r[0] for r in db.execute("SELECT id FROM tariffs")}
            for tid, name, credits, price, sort in DEFAULT_TARIFFS:
                if tid not in existing:
                    db.execute(
                        "INSERT INTO tariffs(id,name,credits,price,active,sort_order) VALUES(?,?,?,?,1,?)",
                        (tid, name, credits, price, sort))

    def _limit(self, db, key, maximum, seconds=60):
        t = _now()
        hk = _hash(key)
        db.execute("DELETE FROM limits WHERE expires <= ?", (t,))
        db.execute(
            "INSERT INTO limits VALUES(?,1,?) ON CONFLICT(key) DO UPDATE SET hits=hits+1",
            (hk, t + seconds))
        over = db.execute("SELECT hits FROM limits WHERE key=?", (hk,)).fetchone()[0] > maximum
        if over:
            raise Problem(429, "Слишком много запросов. Попробуйте позже.")

    # --- Account ---

    def _validate_email(self, email):
        if (not isinstance(email, str) or len(email) > 254
                or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email)):
            raise Problem(400, "Укажите корректный email.")
        return email.strip().lower()

    def _validate_fingerprint(self, fp):
        if not isinstance(fp, str) or not re.fullmatch(r"[0-9a-f]{64}", fp):
            raise Problem(400, "Недопустимый идентификатор устройства.")
        return fp

    def register(self, email, fingerprint, client_ip):
        email = self._validate_email(email)
        fp = self._validate_fingerprint(fingerprint)
        with self.db() as db:
            self._limit(db, "reg:" + client_ip, 5, 300)
            existing = db.execute(
                "SELECT id, token_hash FROM accounts WHERE fingerprint_hash=?", (fp,)
            ).fetchone()
            if existing:
                raise Problem(409, "Устройство уже зарегистрировано. Используйте вход.")
            account_id = str(uuid4())
            token = secrets.token_urlsafe(48)
            t = _now()
            db.execute(
                """INSERT INTO accounts(id,email,fingerprint_hash,token_hash,credits,
                   unlimited,frozen,created,last_seen,daily_spent,daily_reset)
                   VALUES(?,?,?,?,0,0,0,?,?,0,?)""",
                (account_id, email, fp, _hash(token), t, t, _day_start()))
        return {"account_id": account_id, "token": token, "credits": 0, "unlimited": False}

    def auth(self, fingerprint, client_ip):
        fp = self._validate_fingerprint(fingerprint)
        with self.db() as db:
            self._limit(db, "auth:" + client_ip, 10, 60)
            account = db.execute(
                "SELECT * FROM accounts WHERE fingerprint_hash=?", (fp,)
            ).fetchone()
            if not account:
                raise Problem(404, "Устройство не найдено. Зарегистрируйтесь.")
            if account["frozen"]:
                raise Problem(403, "Аккаунт заблокирован. Обратитесь в поддержку.")
            token = secrets.token_urlsafe(48)
            db.execute(
                "UPDATE accounts SET token_hash=?, last_seen=? WHERE id=?",
                (_hash(token), _now(), account["id"]))
        return {
            "account_id": account["id"],
            "token": token,
            "credits": account["credits"],
            "unlimited": bool(account["unlimited"]),
        }

    def _authenticate(self, token):
        if not isinstance(token, str) or len(token) < 32:
            raise Problem(401, "Требуется авторизация.")
        with self.db() as db:
            account = db.execute(
                "SELECT * FROM accounts WHERE token_hash=?", (_hash(token),)
            ).fetchone()
        if not account:
            raise Problem(401, "Сессия истекла. Войдите снова.")
        if account["frozen"]:
            raise Problem(403, "Аккаунт заблокирован.")
        return account

    def balance(self, token, client_ip=""):
        account = self._authenticate(token)
        with self.db() as db:
            if client_ip:
                self._limit(db, "balance:" + client_ip, 30, 60)
            today = _day_start()
            spent = 0
            if account["daily_reset"] == today:
                spent = account["daily_spent"]
            total_activations = db.execute(
                "SELECT COUNT(*) FROM activations WHERE account_id=?",
                (account["id"],)).fetchone()[0]
        return {
            "credits": account["credits"],
            "unlimited": bool(account["unlimited"]),
            "spent_today": spent,
            "total_activations": total_activations,
            "email": account["email"],
        }

    # --- Tariffs ---

    def tariffs(self):
        with self.db() as db:
            rows = db.execute(
                "SELECT id,name,credits,price FROM tariffs WHERE active=1 ORDER BY sort_order"
            ).fetchall()
        return [dict(r) for r in rows]

    # --- Purchases ---

    def purchase(self, token, tariff_id, email, client_ip):
        account = self._authenticate(token)
        email = self._validate_email(email)
        if not isinstance(tariff_id, str):
            raise Problem(400, "Выберите тариф.")
        with self.db() as db:
            self._limit(db, "purchase:" + client_ip, DAILY_PURCHASE_LIMIT, 3600)
            tariff = db.execute(
                "SELECT * FROM tariffs WHERE id=? AND active=1", (tariff_id,)
            ).fetchone()
            if not tariff:
                raise Problem(404, "Тариф не найден или неактивен.")
            if float(tariff["price"]) > MAX_PURCHASE_RUB:
                raise Problem(400, "Сумма превышает допустимый лимит.")
            order_id = str(uuid4())
            t = _now()
            pending_count = db.execute(
                "SELECT COUNT(*) FROM credit_orders WHERE account_id=? AND status='pending' AND created > ?",
                (account["id"], t - 3600)).fetchone()[0]
            if pending_count >= 3:
                raise Problem(429, "Завершите предыдущие покупки перед созданием новой.")
            db.execute(
                """INSERT INTO credit_orders(id,account_id,tariff_id,tariff_name,credits,
                   amount,email,status,created)
                   VALUES(?,?,?,?,?,?,?,'pending',?)""",
                (order_id, account["id"], tariff["id"], tariff["name"],
                 tariff["credits"], tariff["price"], email, t))
        if self.cfg.mode == "demo":
            with self.db() as db:
                db.execute(
                    "UPDATE credit_orders SET status='succeeded', confirmed=? WHERE id=?",
                    (_now(), order_id))
                self._grant_credits(db, account["id"], tariff["credits"])
            return {"order_id": order_id, "status": "succeeded"}
        return_url = self.cfg.origin + "/credits?order=" + order_id
        amount = {"value": tariff["price"], "currency": "RUB"}
        description = f"returny: {tariff['name']}"
        payload = {
            "amount": amount, "capture": True, "description": description,
            "metadata": {"returny_credit_order": order_id},
            "confirmation": {"type": "redirect", "return_url": return_url},
        }
        if self.cfg.vat_code is not None:
            payload["receipt"] = {
                "customer": {"email": email},
                "items": [{
                    "description": description, "quantity": "1.00", "amount": amount,
                    "vat_code": self.cfg.vat_code, "payment_mode": "full_payment",
                    "payment_subject": "service",
                }],
            }
        payment = self.provider.call("", payload, order_id)
        pid = payment.get("id")
        confirmation = payment.get("confirmation", {})
        url = confirmation.get("confirmation_url") if isinstance(confirmation, dict) else None
        if not valid_uuid(pid):
            raise Problem(502, "Не удалось создать платёж.")
        with self.db() as db:
            db.execute(
                "UPDATE credit_orders SET payment_id=?, confirmation_url=? WHERE id=?",
                (pid, url, order_id))
        return {"order_id": order_id, "payment_url": url, "status": "pending"}

    def purchase_status(self, token, order_id):
        account = self._authenticate(token)
        if not isinstance(order_id, str) or not valid_uuid(order_id):
            raise Problem(400, "Некорректный ID заказа.")
        with self.db() as db:
            order = db.execute(
                "SELECT * FROM credit_orders WHERE id=? AND account_id=?",
                (order_id, account["id"])).fetchone()
        if not order:
            raise Problem(404, "Заказ не найден.")
        if order["status"] == "pending" and order["payment_id"] and self.cfg.mode != "demo":
            self._sync_credit_order(order)
            with self.db() as db:
                order = db.execute("SELECT * FROM credit_orders WHERE id=?", (order_id,)).fetchone()
        return {
            "order_id": order["id"],
            "status": order["status"],
            "credits": order["credits"],
            "amount": order["amount"],
            "tariff_name": order["tariff_name"],
        }

    def _sync_credit_order(self, order):
        if not order["payment_id"]:
            return
        try:
            payment = self.provider.read(order["payment_id"])
        except Problem:
            return
        status = payment.get("status")
        if status == "succeeded" and payment.get("paid") is True:
            with self.db() as db:
                db.execute("BEGIN IMMEDIATE")
                current = db.execute(
                    "SELECT status FROM credit_orders WHERE id=?", (order["id"],)
                ).fetchone()
                if current and current["status"] == "pending":
                    db.execute(
                        "UPDATE credit_orders SET status='succeeded', confirmed=? WHERE id=?",
                        (_now(), order["id"]))
                    self._grant_credits(db, order["account_id"], order["credits"])
        elif status == "canceled":
            with self.db() as db:
                db.execute(
                    "UPDATE credit_orders SET status='canceled' WHERE id=? AND status='pending'",
                    (order["id"],))

    def _grant_credits(self, db, account_id, credits):
        if credits == -1:
            db.execute("UPDATE accounts SET unlimited=1 WHERE id=?", (account_id,))
        else:
            db.execute(
                "UPDATE accounts SET credits=credits+? WHERE id=?",
                (credits, account_id))

    def credit_webhook(self, payload):
        if self.cfg.mode == "demo":
            raise Problem(404, "Страница не найдена.")
        event = payload.get("event")
        if event not in ("payment.succeeded", "payment.canceled"):
            return
        obj = payload.get("object")
        if not isinstance(obj, dict):
            raise Problem(400, "Некорректный формат.")
        pid = obj.get("id")
        if not valid_uuid(pid):
            return
        metadata = obj.get("metadata")
        if not isinstance(metadata, dict):
            return
        order_id = metadata.get("returny_credit_order")
        if not order_id or not valid_uuid(order_id):
            return
        with self.db() as db:
            order = db.execute(
                "SELECT * FROM credit_orders WHERE id=? AND (payment_id=? OR payment_id IS NULL)",
                (order_id, pid)).fetchone()
        if not order or order["status"] != "pending":
            return
        if not order["payment_id"]:
            with self.db() as db:
                db.execute(
                    "UPDATE credit_orders SET payment_id=? WHERE id=? AND payment_id IS NULL",
                    (pid, order_id))
        self._sync_credit_order(order)

    # --- Spend credits ---

    def spend(self, token, fingerprint, app_id, app_name="", client_ip=""):
        account = self._authenticate(token)
        fp = self._validate_fingerprint(fingerprint)
        if client_ip:
            with self.db() as db:
                self._limit(db, "spend:" + client_ip, 20, 60)
        if account["fingerprint_hash"] != fp:
            raise Problem(403, "Устройство не совпадает с зарегистрированным.")
        if not isinstance(app_id, str) or not re.fullmatch(r"[1-9][0-9]{0,18}", app_id):
            raise Problem(400, "Некорректный App Store ID.")
        if not isinstance(app_name, str):
            app_name = ""
        app_name = app_name[:200]
        today = _day_start()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            acc = db.execute("SELECT * FROM accounts WHERE id=?", (account["id"],)).fetchone()
            if acc["frozen"]:
                raise Problem(403, "Аккаунт заблокирован.")
            daily = acc["daily_spent"] if acc["daily_reset"] == today else 0
            if daily >= DAILY_SPEND_LIMIT:
                raise Problem(429, f"Дневной лимит ({DAILY_SPEND_LIMIT} восстановлений) исчерпан.")
            if not acc["unlimited"] and acc["credits"] <= 0:
                raise Problem(402, "Недостаточно кредитов. Пополните баланс.")
            if not acc["unlimited"]:
                db.execute(
                    "UPDATE accounts SET credits=credits-1, daily_spent=?, daily_reset=?, last_seen=? WHERE id=?",
                    (daily + 1, today, _now(), account["id"]))
            else:
                db.execute(
                    "UPDATE accounts SET daily_spent=?, daily_reset=?, last_seen=? WHERE id=?",
                    (daily + 1, today, _now(), account["id"]))
            db.execute(
                "INSERT INTO activations(id,account_id,app_id,app_name,created) VALUES(?,?,?,?,?)",
                (str(uuid4()), account["id"], app_id, app_name, _now()))
        remaining = acc["credits"] - (0 if acc["unlimited"] else 1)
        return {"ok": True, "remaining": max(0, remaining), "unlimited": bool(acc["unlimited"])}

    # --- Admin ---

    def admin_tariffs(self):
        with self.db() as db:
            rows = db.execute("SELECT * FROM tariffs ORDER BY sort_order").fetchall()
        return [dict(r) for r in rows]

    def admin_update_tariff(self, tariff_id, body):
        if not isinstance(tariff_id, str) or not tariff_id:
            raise Problem(400, "Укажите ID тарифа.")
        name = body.get("name")
        price = body.get("price")
        active = body.get("active")
        credits = body.get("credits")
        with self.db() as db:
            tariff = db.execute("SELECT * FROM tariffs WHERE id=?", (tariff_id,)).fetchone()
            if not tariff:
                raise Problem(404, "Тариф не найден.")
            if name is not None:
                if not isinstance(name, str) or not name.strip() or len(name) > 100:
                    raise Problem(400, "Название тарифа: 1–100 символов.")
                db.execute("UPDATE tariffs SET name=? WHERE id=?", (name.strip(), tariff_id))
            if price is not None:
                if not isinstance(price, str) or not re.fullmatch(r"[0-9]{1,7}(\.[0-9]{1,2})?", price):
                    raise Problem(400, "Укажите корректную цену.")
                if float(price) > MAX_PURCHASE_RUB:
                    raise Problem(400, f"Максимальная цена: {MAX_PURCHASE_RUB}₽.")
                db.execute("UPDATE tariffs SET price=? WHERE id=?", (price, tariff_id))
            if active is not None:
                db.execute("UPDATE tariffs SET active=? WHERE id=?", (1 if active else 0, tariff_id))
            if credits is not None:
                if not isinstance(credits, int) or credits < -1:
                    raise Problem(400, "Кредиты: -1 (безлимит) или >= 0.")
                db.execute("UPDATE tariffs SET credits=? WHERE id=?", (credits, tariff_id))
        return {"ok": True}

    def admin_create_tariff(self, body):
        tid = body.get("id")
        name = body.get("name")
        price = body.get("price")
        credits = body.get("credits")
        if (not isinstance(tid, str) or not re.fullmatch(r"[a-z0-9-]{1,40}", tid)
                or not isinstance(name, str) or not name.strip()
                or not isinstance(price, str) or not re.fullmatch(r"[0-9]{1,7}(\.[0-9]{1,2})?", price)
                or not isinstance(credits, int) or credits < -1):
            raise Problem(400, "Проверьте все поля тарифа.")
        if float(price) > MAX_PURCHASE_RUB:
            raise Problem(400, f"Максимальная цена: {MAX_PURCHASE_RUB}₽.")
        with self.db() as db:
            existing = db.execute("SELECT 1 FROM tariffs WHERE id=?", (tid,)).fetchone()
            if existing:
                raise Problem(409, "Тариф с таким ID уже существует.")
            sort = db.execute("SELECT COALESCE(MAX(sort_order),0)+1 FROM tariffs").fetchone()[0]
            db.execute(
                "INSERT INTO tariffs(id,name,credits,price,active,sort_order) VALUES(?,?,?,?,1,?)",
                (tid, name.strip(), credits, price, sort))
        return {"ok": True}

    def admin_accounts(self, offset="0"):
        if not re.fullmatch(r"[0-9]{1,8}", offset):
            raise Problem(400, "Некорректный offset.")
        with self.db() as db:
            rows = db.execute(
                """SELECT a.*, COUNT(act.id) as activation_count
                   FROM accounts a LEFT JOIN activations act ON a.id=act.account_id
                   GROUP BY a.id ORDER BY a.created DESC LIMIT 50 OFFSET ?""",
                (int(offset),)).fetchall()
            total = db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
        accounts = []
        for r in rows:
            accounts.append({
                "id": r["id"], "email": r["email"],
                "fingerprint_hash": r["fingerprint_hash"],
                "credits": r["credits"], "unlimited": bool(r["unlimited"]),
                "frozen": bool(r["frozen"]),
                "activations": r["activation_count"],
                "created": r["created"], "last_seen": r["last_seen"],
            })
        return {"accounts": accounts, "total": total}

    def admin_update_account(self, account_id, body):
        if not valid_uuid(account_id):
            raise Problem(400, "Некорректный ID аккаунта.")
        with self.db() as db:
            account = db.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
            if not account:
                raise Problem(404, "Аккаунт не найден.")
            if "frozen" in body:
                db.execute("UPDATE accounts SET frozen=? WHERE id=?",
                           (1 if body["frozen"] else 0, account_id))
            if "credits" in body:
                c = body["credits"]
                if not isinstance(c, int) or c < 0:
                    raise Problem(400, "Кредиты должны быть >= 0.")
                db.execute("UPDATE accounts SET credits=? WHERE id=?", (c, account_id))
            if "unlimited" in body:
                db.execute("UPDATE accounts SET unlimited=? WHERE id=?",
                           (1 if body["unlimited"] else 0, account_id))
            if "reset_fingerprint" in body and body["reset_fingerprint"]:
                new_fp = body.get("new_fingerprint")
                if new_fp:
                    fp = self._validate_fingerprint(new_fp)
                    db.execute("UPDATE accounts SET fingerprint_hash=? WHERE id=?", (fp, account_id))
        return {"ok": True}
