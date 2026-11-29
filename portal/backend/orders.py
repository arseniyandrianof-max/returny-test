from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
from uuid import UUID, uuid4

from .config import PLATFORMS, STATIC
from .payments import Problem, YooKassa, checked_payment, valid_uuid


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def now():
    return int(time.time())


class Store:
    def __init__(self, settings, provider=None):
        self.cfg = settings
        self.provider = provider if provider is not None else YooKassa(settings)
        self.examples = json.loads((STATIC / "catalog-examples.json").read_text(encoding="utf-8"))
        settings.database.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not settings.database.exists():
            settings.database.touch(mode=0o600)
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS environment (id INTEGER PRIMARY KEY, mode TEXT, shop TEXT);
                CREATE TABLE IF NOT EXISTS orders (
                    id TEXT PRIMARY KEY, secret_hash TEXT NOT NULL UNIQUE, platform TEXT NOT NULL,
                    amount TEXT NOT NULL, created INTEGER NOT NULL, return_url TEXT NOT NULL,
                    vat INTEGER, email_hash TEXT NOT NULL, payment_id TEXT UNIQUE, confirmation_url TEXT,
                    status TEXT NOT NULL DEFAULT 'pending', checked INTEGER NOT NULL DEFAULT 0,
                    service_status TEXT NOT NULL DEFAULT 'new', note TEXT NOT NULL DEFAULT '',
                    revision INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS tickets (
                    secret_hash TEXT PRIMARY KEY, order_id TEXT NOT NULL, platform TEXT NOT NULL, expires INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS limits (key TEXT PRIMARY KEY, hits INTEGER NOT NULL, expires INTEGER NOT NULL);
            """)
            db.execute("BEGIN IMMEDIATE")
            if "revision" not in {row[1] for row in db.execute("PRAGMA table_info(orders)")}:
                db.execute("ALTER TABLE orders ADD COLUMN revision INTEGER NOT NULL DEFAULT 0")
            db.execute("INSERT OR IGNORE INTO environment VALUES(1,?,?)", (settings.mode, settings.shop))
            current = db.execute("SELECT mode,shop FROM environment WHERE id=1").fetchone()
            if tuple(current) != (settings.mode, settings.shop):
                raise ValueError("Выберите отдельную RETURNY_DB для этого магазина и режима.")

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.cfg.database, timeout=8)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def limit(self, key, maximum, seconds=60):
        t = now()
        key = digest(key)
        with self.db() as db:
            db.execute("DELETE FROM limits WHERE expires <= ?", (t,))
            db.execute("""INSERT INTO limits VALUES(?,1,?) ON CONFLICT(key) DO UPDATE SET hits=hits+1""",
                       (key, t + seconds))
            over = db.execute("SELECT hits FROM limits WHERE key=?", (key,)).fetchone()[0] > maximum
        if over:
            raise Problem(429, "Слишком много запросов. Попробуйте позже.")

    def config(self):
        return dict(mode=self.cfg.mode, amount=self.cfg.amount, currency="RUB", catalog=self.examples["groups"],
                    catalog_checked_on=self.examples["checked_on"], links=self.cfg.links,
                    receipt_email_required=self.cfg.vat_code is not None,
                    platforms=[dict(id=k, label=v[0], available=self.cfg.artifact(k) is not None)
                               for k, v in PLATFORMS.items()])

    def token_hash(self, token):
        if not valid_uuid(token) or UUID(token).version != 4:
            raise Problem(401, "Введите секретный код заказа.")
        return digest(token)

    def find(self, token):
        key = self.token_hash(token)
        with self.db() as db:
            order = db.execute("SELECT * FROM orders WHERE secret_hash=?", (key,)).fetchone()
        if order is None:
            raise Problem(404, "Заказ с этим кодом не найден.")
        return order

    def view(self, order):
        return dict(id=order["id"], status=order["status"], service_status=order["service_status"],
                    amount=order["amount"], currency="RUB", platform=order["platform"], mode=self.cfg.mode,
                    confirmation_url=order["confirmation_url"] if order["status"] == "pending" else None)

    def create(self, token, body, client):
        key = self.token_hash(token)
        platform = body.get("platform")
        if not isinstance(platform, str) or platform not in PLATFORMS:
            raise Problem(400, "Выберите сборку для компьютера.")
        email = body.get("email", "")
        if not isinstance(email, str) or len(email) > 254 or (email and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email)):
            raise Problem(400, "Проверьте адрес для чека.")
        if self.cfg.vat_code is not None and not email:
            raise Problem(400, "Для чека нужен адрес электронной почты.")
        email_hash = hmac.digest(token.encode(), email.encode(), "sha256").hex() if email else ""
        self.limit("create:" + client, 24, 180)
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            order = db.execute("SELECT * FROM orders WHERE secret_hash=?", (key,)).fetchone()
            if order is None:
                if self.cfg.artifact(platform) is None:
                    raise Problem(503, "Сборка пока недоступна для загрузки.")
                order_id = str(uuid4())
                url = self.cfg.origin + "/order?id=" + order_id
                db.execute("""INSERT INTO orders(id, secret_hash, platform, amount, created, return_url, vat,
                              email_hash, confirmation_url) VALUES (?,?,?,?,?,?,?,?,?)""",
                           (order_id, key, platform, self.cfg.amount, now(), url, self.cfg.vat_code,
                            email_hash, url if self.cfg.mode == "demo" else None))
                order = db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if order["platform"] != platform or order["email_hash"] != email_hash:
            raise Problem(409, "Этот код уже относится к другому заказу.")
        if self.cfg.mode != "demo" and not order["payment_id"]:
            # The provider guarantees Idempotence-Key for 24h. Never replay an older ambiguous creation.
            if now() - order["created"] >= 23 * 3600:
                raise Problem(409, "Срок создания платежа истёк. Проверьте заказ у поддержки.")
            payment = self.provider.create(order, email)
            order = self.sync(order, payment)
        return self.view(order)

    def sync(self, order, payment, expected_id=None):
        pid, status, url = checked_payment(self.cfg, order, payment, expected_id)
        with self.db() as db:
            db.execute("""UPDATE orders SET payment_id=?, status=?, checked=?,
                          confirmation_url=COALESCE(?,confirmation_url)
                          WHERE id=? AND (payment_id IS NULL OR payment_id=?)
                          AND (status='pending' OR (status='succeeded' AND ? IN ('succeeded','refunded')))""",
                       (pid, status, now(), url, order["id"], pid, status))
            current = db.execute("SELECT * FROM orders WHERE id=?", (order["id"],)).fetchone()
            if current["payment_id"] != pid:
                raise Problem(409, "Платёж не соответствует заказу.")
            if current["status"] == "refunded":
                db.execute("DELETE FROM tickets WHERE order_id=?", (order["id"],))
        return current

    def status(self, token):
        order = self.find(token)
        interval = {"pending": 3, "succeeded": 60}.get(order["status"])
        if (self.cfg.mode != "demo" and order["payment_id"] and interval is not None
                and order["checked"] <= now() - interval):
            self.limit("read:" + order["id"], 15)
            order = self.sync(order, self.provider.read(order["payment_id"]), order["payment_id"])
        return self.view(order)

    def webhook(self, payload):
        if self.cfg.mode == "demo":
            raise Problem(404, "Страница не найдена.")
        event = payload.get("event")
        if event not in ("payment.succeeded", "payment.canceled", "refund.succeeded"):
            return
        obj = payload.get("object")
        id_field = "payment_id" if event == "refund.succeeded" else "id"
        if not isinstance(obj, dict) or not valid_uuid(obj.get(id_field)):
            raise Problem(400, "Некорректный формат уведомления.")
        pid = obj[id_field]
        with self.db() as db:
            order = db.execute("SELECT * FROM orders WHERE payment_id=?", (pid,)).fetchone()
            metadata = obj.get("metadata")
            if order is None and isinstance(metadata, dict) and valid_uuid(metadata.get("returny_order")):
                order = db.execute("SELECT * FROM orders WHERE id=? AND payment_id IS NULL",
                                   (metadata["returny_order"],)).fetchone()
        if order and (order["status"] == "pending" or
                      (event == "refund.succeeded" and order["status"] == "succeeded")):
            self.limit("notify:" + order["id"], 24)
            self.sync(order, self.provider.read(pid), pid)

    def demo_confirm(self, token):
        if self.cfg.mode != "demo":
            raise Problem(404, "Страница не найдена.")
        order = self.find(token)
        with self.db() as db:
            db.execute("UPDATE orders SET status='succeeded' WHERE id=? AND status='pending'", (order["id"],))
        return self.view(self.find(token))

    def download(self, token, platform):
        order = self.find(token)
        if order["status"] != "succeeded":
            raise Problem(403, "Ссылка появится после подтверждения оплаты.")
        if self.cfg.artifact(platform) is None:
            raise Problem(404, "Сборка недоступна.")
        self.limit("issue:" + order["id"], 15)
        if self.cfg.mode != "demo" and order["checked"] <= now() - 60:
            order = self.sync(order, self.provider.read(order["payment_id"]), order["payment_id"])
            if order["status"] != "succeeded":
                raise Problem(403, "Доступ по этому платежу закрыт.")
        ticket = secrets.token_urlsafe(32)
        with self.db() as db:
            db.execute("DELETE FROM tickets WHERE expires<=?", (now(),))
            db.execute("INSERT INTO tickets VALUES(?,?,?,?)", (digest(ticket), order["id"], platform, now() + 120))
        return {"url": "/files/" + ticket}

    def redeem(self, ticket):
        key = digest(ticket)
        # Reconcile even if a refund webhook was missed between issuance and opening the link.
        if self.cfg.mode != "demo":
            with self.db() as db:
                order = db.execute("""SELECT o.* FROM tickets t JOIN orders o ON t.order_id=o.id
                                    WHERE t.secret_hash=? AND t.expires>? AND o.status='succeeded'""",
                                   (key, now())).fetchone()
            if order is not None:
                self.limit("redeem:" + order["id"], 20)
                self.sync(order, self.provider.read(order["payment_id"]), order["payment_id"])
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT t.platform FROM tickets t JOIN orders o ON t.order_id=o.id WHERE
                              t.secret_hash=? AND t.expires>? AND o.status='succeeded'""",
                             (key, now())).fetchone()
            if not row:
                raise Problem(404, "Ссылка истекла. Получите новую ссылку в заказе.")
            path = self.cfg.artifact(row["platform"])
            if path is None:
                raise Problem(404, "Сборка недоступна.")
            db.execute("DELETE FROM tickets WHERE secret_hash=?", (key,))
        return path

    def admin(self, token):
        if not self.cfg.admin_token or not token.isascii() or not hmac.compare_digest(self.cfg.admin_token, token):
            raise Problem(401, "Для входа нужен токен администратора.")

    def list_orders(self, offset):
        if not re.fullmatch(r"[0-9]{1,8}", offset):
            raise Problem(400, "Проверьте номер страницы.")
        with self.db() as db:
            records = db.execute("SELECT * FROM orders ORDER BY created DESC,rowid DESC LIMIT 50 OFFSET ?",
                                 (int(offset),)).fetchall()
            total = db.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        orders = []
        for row in records:
            item = self.view(row)
            item.pop("confirmation_url")
            item.update(note=row["note"], revision=row["revision"],
                        created_at=datetime.fromtimestamp(row["created"], timezone.utc).isoformat())
            orders.append(item)
        return {"orders": orders, "total": total}

    def manage(self, order_id, body):
        stage, note = body.get("service_status"), body.get("note")
        revision = body.get("revision")
        if type(revision) is not int or not 0 <= revision < 2**63 - 1:
            raise Problem(400, "Обновите список заказов перед сохранением.")
        if stage not in ("new", "in_progress", "done") or not isinstance(note, str) or len(note) > 1000:
            raise Problem(400, "Проверьте этап заказа и длину заметки (до 1000 символов).")
        with self.db() as db:
            result = db.execute("""UPDATE orders SET service_status=?,note=?,revision=revision+1
                                 WHERE id=? AND revision=?""", (stage, note, order_id, revision))
            if result.rowcount == 0:
                if db.execute("SELECT 1 FROM orders WHERE id=?", (order_id,)).fetchone():
                    raise Problem(409, "Другой оператор изменил заказ. Обновите список и сохраните ещё раз.")
                raise Problem(404, "Заказ не найден.")
        return {"ok": True, "revision": revision + 1}
