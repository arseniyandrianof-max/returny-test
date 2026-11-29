"""Machine fingerprint, server license API client and local token storage."""

import hashlib
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path
from urllib import error, request


_SALT = b"returny-device-fingerprint-v1"


def _run_cmd(args, timeout=5):
    try:
        result = subprocess.run(
            args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL, timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return result.stdout.decode(errors="replace").strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _mac_serial():
    out = _run_cmd(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"])
    match = re.search(r'"IOPlatformSerialNumber"\s*=\s*"([^"]+)"', out)
    return match.group(1) if match else ""


def _mac_hardware_uuid():
    out = _run_cmd(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"])
    match = re.search(r'"IOPlatformUUID"\s*=\s*"([^"]+)"', out)
    return match.group(1) if match else ""


def _win_serial():
    out = _run_cmd(["wmic", "bios", "get", "serialnumber"])
    lines = [l.strip() for l in out.splitlines() if l.strip() and l.strip().lower() != "serialnumber"]
    return lines[0] if lines else ""


def _win_uuid():
    out = _run_cmd(["wmic", "csproduct", "get", "uuid"])
    lines = [l.strip() for l in out.splitlines() if l.strip() and l.strip().lower() != "uuid"]
    return lines[0] if lines else ""


def machine_fingerprint():
    parts = [platform.node()]
    if sys.platform == "darwin":
        parts.append(_mac_serial())
        parts.append(_mac_hardware_uuid())
    elif sys.platform == "win32":
        parts.append(_win_serial())
        parts.append(_win_uuid())
    else:
        parts.append(_run_cmd(["cat", "/etc/machine-id"]))
    raw = "|".join(parts).encode()
    return hashlib.sha256(_SALT + raw).hexdigest()


def _config_dir():
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    elif os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    folder = base / "returny"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _token_path():
    return _config_dir() / "license.json"


def save_token(token, account_id, server_url):
    data = {"token": token, "account_id": account_id, "server": server_url}
    path = _token_path()
    path.write_text(json.dumps(data), encoding="utf-8")
    if os.name == "posix":
        path.chmod(0o600)


def load_token():
    path = _token_path()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("token") and data.get("server"):
            return data
    except (json.JSONDecodeError, OSError):
        pass
    return None


def clear_token():
    path = _token_path()
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


class LicenseError(Exception):
    pass


class NeedCredits(LicenseError):
    def __init__(self, tariffs, server_url):
        self.tariffs = tariffs
        self.server_url = server_url
        super().__init__("Недостаточно кредитов.")


class LicenseClient:
    def __init__(self, server_url=None):
        saved = load_token()
        self._server = server_url or (saved["server"] if saved else None)
        self._token = saved["token"] if saved else None
        self._account_id = saved["account_id"] if saved else None
        self._fingerprint = machine_fingerprint()

    @property
    def is_registered(self):
        return self._token is not None

    @property
    def server_url(self):
        return self._server

    @property
    def fingerprint(self):
        return self._fingerprint

    def _api(self, method, path, body=None):
        if not self._server:
            raise LicenseError("Сервер не настроен.")
        url = self._server.rstrip("/") + path
        headers = {"Accept": "application/json"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode()
            headers["Content-Type"] = "application/json"
        req = request.Request(url, data=data, headers=headers, method=method)
        try:
            with request.urlopen(req, timeout=15) as resp:
                return json.loads(resp.read(512_000))
        except error.HTTPError as exc:
            try:
                detail = json.loads(exc.read(32_000))
                msg = detail.get("error", "Ошибка сервера.")
            except (json.JSONDecodeError, OSError):
                msg = f"Ошибка {exc.code}."
            if exc.code == 402:
                tariffs = self.tariffs()
                raise NeedCredits(tariffs, self._server) from None
            raise LicenseError(msg) from None
        except (error.URLError, OSError, ValueError) as exc:
            raise LicenseError("Нет связи с сервером лицензий.") from None

    def register(self, email):
        result = self._api("POST", "/api/license/register", {
            "email": email, "fingerprint": self._fingerprint})
        self._token = result["token"]
        self._account_id = result["account_id"]
        save_token(self._token, self._account_id, self._server)
        return result

    def auth(self):
        result = self._api("POST", "/api/license/auth", {
            "fingerprint": self._fingerprint})
        self._token = result["token"]
        self._account_id = result["account_id"]
        save_token(self._token, self._account_id, self._server)
        return result

    def balance(self):
        return self._api("GET", "/api/license/balance")

    def tariffs(self):
        return self._api("GET", "/api/license/tariffs")

    def purchase(self, tariff_id, email):
        return self._api("POST", "/api/license/purchase", {
            "tariff_id": tariff_id, "email": email})

    def spend(self, app_id, app_name=""):
        return self._api("POST", "/api/license/spend", {
            "fingerprint": self._fingerprint,
            "app_id": str(app_id), "app_name": app_name})

    def check_and_spend(self, app_id, app_name=""):
        bal = self.balance()
        if not bal.get("unlimited") and bal.get("credits", 0) <= 0:
            tariffs = self.tariffs()
            raise NeedCredits(tariffs, self._server)
        return self.spend(app_id, app_name)
