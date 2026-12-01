"""Phone-only restoration sessions that wrap the returny-store Go module.

Each session spawns one returny-store process and communicates via stdin/stdout
JSON lines. Sessions expire after inactivity. Downloaded IPAs are stored in a
temporary directory and cleaned up on session end.
"""

import json
import sys
import logging
import os
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from http import HTTPStatus

from .payments import Problem

logger = logging.getLogger(__name__)

STORE_BINARY = os.environ.get("RETURNY_STORE_BIN", "returny-store")
SESSION_TTL = int(os.environ.get("RETURNY_ONLINE_TTL", "600"))
MAX_SESSIONS = int(os.environ.get("RETURNY_ONLINE_MAX", "50"))
DOWNLOAD_TIMEOUT = int(os.environ.get("RETURNY_DOWNLOAD_TIMEOUT", "300"))
IPA_CACHE_TTL = int(os.environ.get("RETURNY_IPA_CACHE_TTL", "1800"))

ERROR_MESSAGES = {
    "input": "Некорректный запрос.",
    "not_prepared": "Сервер ещё запускается. Попробуйте через минуту.",
    "signed_out": "Сеанс истёк. Войдите заново.",
    "credentials_rejected": "Apple отклонил логин или пароль.",
    "verification_possible": "Введите код подтверждения Apple.",
    "unverified_code": "Неверный код подтверждения.",
    "expired": "Сеанс Apple истёк. Войдите заново.",
    "license": "Этот выпуск не доступен для вашего аккаунта.",
    "unavailable": "Выпуск временно недоступен в Apple.",
    "timeout": "Apple не ответил вовремя. Попробуйте снова.",
    "rate_limited": "Слишком много запросов к Apple. Подождите минуту.",
    "network": "Ошибка сети. Проверьте подключение.",
    "prepare": "Не удалось запустить сервис.",
    "prepare_dns": "Не удалось связаться с Apple. Проверьте DNS.",
    "prepare_network": "Не удалось связаться с Apple.",
    "prepare_timeout": "Apple не ответил. Повторите позже.",
    "auth_service": "Служба входа Apple временно недоступна.",
    "auth_response": "Apple отклонил вход. Проверьте данные.",
    "auth": "Не удалось войти в Apple ID. Проверьте логин и пароль.",
    "storage": "Ошибка хранилища на сервере.",
    "package": "Не удалось подготовить пакет.",
    "download_transfer_timeout": "Загрузка прервалась. Повторите.",
    "download_request_timeout": "Apple не выдал файл вовремя.",
    "runtime_wait": "Сервис загружает компоненты. Подождите.",
    "runtime_blocked": "Компоненты заблокированы. Обратитесь в поддержку.",
    "runtime_load": "Не удалось загрузить компоненты.",
    "probe": "Не удалось проверить доступность.",
    "listing_unknown": "Не удалось проверить наличие в App Store.",
    "listed": "Выпуск доступен в App Store. Восстановление не требуется.",
}

MANIFEST_TEMPLATE = """\
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" \
"http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
<key>items</key>
<array><dict>
  <key>assets</key>
  <array><dict>
    <key>kind</key><string>software-package</string>
    <key>url</key><string>{ipa_url}</string>
  </dict></array>
  <key>metadata</key>
  <dict>
    <key>bundle-identifier</key><string>{bundle_id}</string>
    <key>bundle-version</key><string>{version}</string>
    <key>kind</key><string>software</string>
    <key>title</key><string>{title}</string>
  </dict>
</dict></array>
</dict>
</plist>"""


class OnlineSession:
    def __init__(self, store_binary):
        self.id = secrets.token_urlsafe(24)
        self.token = secrets.token_urlsafe(32)
        self.created = time.time()
        self.last_active = time.time()
        self.lock = threading.Lock()
        self.account = None
        self.needs_code = False
        self._pending_account = None
        self._pending_password = None
        self.ipa_path = None
        self.ipa_info = None
        self.download_token = None
        self.work_dir = Path(tempfile.mkdtemp(prefix="returny-online-"))
        self._proc = None
        self._start_process(store_binary)

    def _start_process(self, binary):
        try:
            self._proc = subprocess.Popen(
                [binary],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=sys.stderr,
                cwd=str(self.work_dir),
            )
        except FileNotFoundError:
            raise Problem(503, "Сервис восстановления не установлен на сервере.")

    def _send(self, req, timeout=60):
        if not self._proc or self._proc.poll() is not None:
            raise Problem(503, "Процесс завершился. Создайте новый сеанс.")
        line = json.dumps(req, ensure_ascii=False) + "\n"
        try:
            self._proc.stdin.write(line.encode())
            self._proc.stdin.flush()
        except (BrokenPipeError, OSError):
            raise Problem(503, "Процесс завершился. Создайте новый сеанс.")
        result = []
        done = threading.Event()

        def read_line():
            try:
                raw = self._proc.stdout.readline()
                if raw:
                    result.append(json.loads(raw))
                else:
                    result.append({"error": "process_exit"})
            except Exception:
                result.append({"error": "process_exit"})
            done.set()

        reader = threading.Thread(target=read_line, daemon=True)
        reader.start()
        if not done.wait(timeout=timeout):
            raise Problem(504, "Операция не завершилась вовремя.")
        resp = result[0]
        if resp.get("error"):
            logger.debug("store response error: %s", resp["error"])
        return resp

    def touch(self):
        self.last_active = time.time()

    def prepare(self):
        return self._send({"Op": "prepare"}, timeout=120)

    def login(self, account, password, code=""):
        req = {"Op": "login", "Account": account, "Password": password}
        if code:
            req["Code"] = code
        resp = self._send(req, timeout=30)
        if resp.get("error") == "verification_possible":
            self.needs_code = True
            self._pending_account = account
            self._pending_password = password
            return resp
        if resp.get("account"):
            self.account = resp["account"]
            self.needs_code = False
            self._pending_account = None
            self._pending_password = None
        return resp

    def verify(self, code):
        if not self._pending_account or not self._pending_password:
            raise Problem(400, "Нет ожидающего подтверждения.")
        return self.login(self._pending_account, self._pending_password, code)

    def catalog(self):
        return self._send({"Op": "catalog"}, timeout=15)

    def probe(self, app_id):
        return self._send({"Op": "probe", "ID": app_id}, timeout=60)

    def download(self, app_id, title="app"):
        ipa_name = f"{title}_{app_id}.ipa"
        ipa_path = str(self.work_dir / ipa_name)
        resp = self._send(
            {"Op": "download", "ID": app_id, "Path": ipa_path},
            timeout=DOWNLOAD_TIMEOUT,
        )
        if not resp.get("error"):
            self.ipa_path = Path(ipa_path)
            self.download_token = secrets.token_urlsafe(32)
            self.ipa_info = {"id": app_id, "title": title}
            try:
                import zipfile, plistlib
                z = zipfile.ZipFile(ipa_path)
                for name in z.namelist():
                    if name.endswith('/Info.plist') and name.count('/') == 2:
                        plist = plistlib.loads(z.read(name))
                        self.ipa_info["bundle_id"] = plist.get("CFBundleIdentifier", "")
                        self.ipa_info["version"] = plist.get("CFBundleShortVersionString", "1.0")
                        self.ipa_info["display_name"] = plist.get("CFBundleDisplayName") or plist.get("CFBundleName") or title
                        break
                z.close()
            except Exception:
                pass
        return resp

    def close(self):
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.stdin.close()
                self._proc.wait(timeout=5)
            except Exception:
                self._proc.kill()
        if self.work_dir.exists():
            shutil.rmtree(self.work_dir, ignore_errors=True)


class OnlineManager:
    def __init__(self, origin, store_binary=STORE_BINARY):
        self.origin = origin
        self.store_binary = store_binary
        self.sessions = {}
        self.lock = threading.Lock()
        self._active_downloads = set()
        self._ipa_cache = {}
        self._ipa_cache_dir = Path(tempfile.mkdtemp(prefix="returny-ipa-cache-"))
        self._start_cleanup()

    def _start_cleanup(self):
        def cleanup_loop():
            while True:
                time.sleep(60)
                self._cleanup()

        t = threading.Thread(target=cleanup_loop, daemon=True)
        t.start()

    def _cleanup(self):
        now = time.time()
        expired = []
        with self.lock:
            for sid, session in list(self.sessions.items()):
                if now - session.last_active > SESSION_TTL:
                    expired.append(sid)
            for sid in expired:
                s = self.sessions.pop(sid)
                s.close()
            for key in list(self._ipa_cache):
                entry = self._ipa_cache[key]
                if now - entry["time"] > IPA_CACHE_TTL or not entry["path"].exists():
                    try:
                        entry["path"].unlink(missing_ok=True)
                    except OSError:
                        pass
                    del self._ipa_cache[key]
        if expired:
            logger.info("Cleaned up %d expired online sessions", len(expired))

    def _get_session(self, token):
        with self.lock:
            for session in self.sessions.values():
                if session.token == token:
                    session.touch()
                    return session
        raise Problem(401, "Сеанс не найден или истёк.")

    def _get_session_by_download(self, download_token):
        with self.lock:
            for session in self.sessions.values():
                if session.download_token == download_token:
                    session.touch()
                    return session
        raise Problem(404, "Ссылка на загрузку истекла.")

    def _check_error(self, resp):
        err = resp.get("error")
        if err:
            msg = ERROR_MESSAGES.get(err, f"Ошибка: {err}")
            status = 502 if err in ("network", "timeout", "prepare_network") else 400
            if err == "verification_possible":
                return resp
            raise Problem(status, msg)
        return resp

    def create_session(self, client_ip):
        with self.lock:
            if len(self.sessions) >= MAX_SESSIONS:
                raise Problem(503, "Сервер занят. Попробуйте позже.")
            session = OnlineSession(self.store_binary)
            prep = session.prepare()
            if prep.get("error"):
                session.close()
                self._check_error(prep)
            self.sessions[session.id] = session
        return {"token": session.token}

    def login(self, token, account, password):
        session = self._get_session(token)
        with session.lock:
            if session.account:
                raise Problem(400, "Вы уже вошли.")
            resp = session.login(account, password)
            if resp.get("error") == "verification_possible":
                return {"needs_code": True}
            self._check_error(resp)
            return {"account": resp.get("account")}

    def verify(self, token, code):
        session = self._get_session(token)
        with session.lock:
            if not session.needs_code:
                raise Problem(400, "Код не запрашивался.")
            resp = session.verify(code)
            if resp.get("error") == "verification_possible":
                return {"needs_code": True}
            self._check_error(resp)
            return {"account": resp.get("account")}

    def probe(self, token, app_id):
        session = self._get_session(token)
        with session.lock:
            if not session.account:
                raise Problem(401, "Сначала войдите в аккаунт.")
            resp = session.probe(app_id)
            self._check_error(resp)
            return {"available": resp.get("available", False), "version": resp.get("version", "")}

    def download(self, token, app_id, title="app"):
        session = self._get_session(token)
        with session.lock:
            if not session.account:
                raise Problem(401, "Сначала войдите в аккаунт.")
            if (session.ipa_path and session.ipa_path.exists()
                    and session.ipa_info and session.ipa_info.get("id") == app_id):
                return {"download_token": session.download_token}
            cache_key = (session.account, app_id)
            cached = self._ipa_cache.get(cache_key)
            if cached and cached["path"].exists() and time.time() - cached["time"] < IPA_CACHE_TTL:
                session.ipa_path = cached["path"]
                session.download_token = secrets.token_urlsafe(32)
                session.ipa_info = dict(cached["info"])
                logger.info("IPA cache hit for app %s", app_id)
                return {"download_token": session.download_token}
            with self.lock:
                if cache_key in self._active_downloads:
                    raise Problem(409, "Загрузка этого приложения уже идёт. Подождите.")
                self._active_downloads.add(cache_key)
            try:
                resp = session.download(app_id, title)
                self._check_error(resp)
                if session.ipa_path and session.ipa_path.exists() and session.ipa_info:
                    cache_name = f"{app_id}_{secrets.token_hex(8)}.ipa"
                    cache_path = self._ipa_cache_dir / cache_name
                    try:
                        os.link(str(session.ipa_path), str(cache_path))
                    except OSError:
                        try:
                            shutil.copy2(str(session.ipa_path), str(cache_path))
                        except OSError:
                            cache_path = None
                    if cache_path and cache_path.exists():
                        self._ipa_cache[cache_key] = {
                            "path": cache_path,
                            "info": dict(session.ipa_info),
                            "time": time.time(),
                        }
                return {"download_token": session.download_token}
            finally:
                with self.lock:
                    self._active_downloads.discard(cache_key)

    def manifest(self, download_token):
        session = self._get_session_by_download(download_token)
        if not session.ipa_path or not session.ipa_path.exists():
            raise Problem(404, "Файл не найден.")
        info = session.ipa_info or {}
        ipa_url = f"{self.origin}/api/online/ipa/{download_token}"
        bundle_id = info.get("bundle_id") or f"com.returny.restored.{info.get('id', 'app')}"
        return MANIFEST_TEMPLATE.format(
            ipa_url=ipa_url,
            bundle_id=bundle_id,
            version=info.get("version", "1.0"),
            title=info.get("display_name") or info.get("title", "Приложение"),
        )

    def ipa_file(self, download_token):
        session = self._get_session_by_download(download_token)
        if not session.ipa_path or not session.ipa_path.exists():
            raise Problem(404, "Файл не найден.")
        return session.ipa_path

    def close_session(self, token):
        session = self._get_session(token)
        with self.lock:
            self.sessions.pop(session.id, None)
        session.close()
