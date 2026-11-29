from dataclasses import dataclass, field
from decimal import Decimal
import os
from pathlib import Path
import re
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "portal" / "static"
WINDOWS_RELEASE = "1.1.5"
MACOS_RELEASE = "1.1.5"
PLATFORMS = {
    "windows": ("Windows x64", f"returny-{WINDOWS_RELEASE}-Windows-x64.zip"),
    "mac-arm": ("Mac с Apple Silicon", f"returny-{MACOS_RELEASE}-Apple-Silicon.dmg"),
    "mac-intel": ("Mac с Intel", f"returny-{MACOS_RELEASE}-Intel.dmg"),
}
LOOPBACK = {"localhost", "127.0.0.1", "::1"}


@dataclass(frozen=True)
class Settings:
    mode: str
    origin: str
    database: Path
    releases: Path
    amount: str
    admin_token: str
    shop: str
    secret: str
    vat_code: int | None
    links: dict[str, str] = field(default_factory=dict)
    workspace_outputs: Path | None = None

    @classmethod
    def load(cls):
        mode = os.getenv("RETURNY_MODE", "demo")
        if mode not in {"demo", "test", "live"}:
            raise ValueError("RETURNY_MODE должен быть demo, test или live.")
        origin = os.getenv("RETURNY_PUBLIC_URL", "http://127.0.0.1:8765").rstrip("/")
        parsed = urlsplit(origin)
        if (not parsed.hostname or parsed.scheme not in {"http", "https"} or parsed.path
                or parsed.query or parsed.fragment or parsed.username or parsed.password):
            raise ValueError("Укажите в RETURNY_PUBLIC_URL адрес сайта без пути.")
        if mode == "demo" and parsed.hostname not in LOOPBACK:
            raise ValueError("Демо запускается только на localhost.")
        admin = os.getenv("RETURNY_ADMIN_TOKEN", "")
        if admin and (not admin.isascii() or len(admin) < 32 or len(admin) > 256 or any(c.isspace() for c in admin)):
            raise ValueError("RETURNY_ADMIN_TOKEN должен содержать 32–256 символов ASCII без пробелов.")
        shop = os.getenv("YOOKASSA_SHOP_ID", "")
        secret = os.getenv("YOOKASSA_SECRET_KEY", "")
        if mode != "demo" and (parsed.scheme != "https" or not shop.isdecimal() or not secret or not admin):
            raise ValueError("Для ЮKassa задайте HTTPS-адрес, магазин, секретный ключ и токен администратора.")
        if (mode == "test" and secret.startswith("live_")) or (mode == "live" and secret.startswith("test_")):
            raise ValueError("Ключ ЮKassa относится к другому режиму магазина.")
        price = os.getenv("RETURNY_PRICE_RUB", "299.00" if mode == "demo" else "")
        if not re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,2})?", price) or Decimal(price) <= 0:
            raise ValueError("Укажите положительную цену RETURNY_PRICE_RUB в рублях.")
        receipt = os.getenv("RETURNY_RECEIPT_VAT_CODE", "")
        if receipt and (not receipt.isdecimal() or not 1 <= int(receipt) <= 12):
            raise ValueError("Недопустимое значение RETURNY_RECEIPT_VAT_CODE.")
        releases = ROOT / "build" / "releases"
        workspace_outputs = None
        if mode == "demo" and "RETURNY_RELEASE_DIR" not in os.environ and not releases.is_dir():
            workspace_outputs = ROOT.parent / "outputs"
        links = {}
        for name in ("support", "terms", "privacy"):
            variable = f"RETURNY_{name.upper()}_URL"
            url = os.getenv(variable, "")
            if url:
                target = urlsplit(url)
                if (target.scheme != "https" or not target.hostname or target.username or target.password
                        or "\\" in url or any(c.isspace() for c in url)):
                    raise ValueError(f"{variable} должен быть HTTPS-ссылкой.")
                links[name] = url
        return cls(mode, origin, Path(os.getenv("RETURNY_DB", ROOT / "build" / "portal" / f"{mode}.sqlite3")),
                   Path(os.getenv("RETURNY_RELEASE_DIR", releases)), format(Decimal(price), ".2f"),
                   admin, shop, secret, int(receipt) if receipt else None, links, workspace_outputs)

    def artifact(self, platform):
        if not isinstance(platform, str) or platform not in PLATFORMS:
            return None
        folder = self.releases
        if self.workspace_outputs is not None:
            version = WINDOWS_RELEASE if platform == "windows" else MACOS_RELEASE
            folder = self.workspace_outputs / f"returny-{version}"
        path = folder / PLATFORMS[platform][1]
        return path if path.is_file() and not path.is_symlink() and path.stat().st_size > 0 else None
