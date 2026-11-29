"""returny desktop. All Apple Account and USB operations run on this computer."""
import argparse
from pathlib import Path
from queue import Queue
import re
import sys
import threading
from time import monotonic

from PySide6.QtCore import QEvent, QObject, QRegularExpression, QSignalBlocker, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QRegularExpressionValidator
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QFrame, QHBoxLayout, QLineEdit,
    QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QProgressBar, QScrollArea,
    QLayout, QSizePolicy, QToolButton, QWidget,
)

from . import device
from .appearance import Backdrop, ChoiceBox, STYLE, Sidebar, app_mark, button, font, label, page_symbol, stack
from .app_artwork import catalog_icon, group_icon
from .history_aliases import matches_purchase
from .licensing import LicenseClient, LicenseError, NeedCredits, clear_token
from .package_info import PackageError, parse_app_id, read_package
from .staging import DownloadWorkspace
from .store import CatalogSearch, Store, StoreError, StoreOfferDeclined, StoreSessionEnded


class Events(QObject):
    finished = Signal(object, object, bool)
    second_factor = Signal(object)
    progress = Signal(int)
    search_progress = Signal(int, int)


def row(container, *widgets):
    line = QHBoxLayout()
    line.setContentsMargins(0, 0, 0, 0)
    line.setSpacing(10)
    for widget in widgets:
        if widget is None:
            line.addStretch()
        else:
            line.addWidget(widget)
    container.addLayout(line)
    return line


def card(container):
    frame = QFrame()
    frame.setObjectName("card")
    layout = stack(frame, margin=14, gap=4)
    container.addWidget(frame)
    return layout


def field(container, title, hint="", *, secret=False):
    caption = label(title, "field")
    edit = QLineEdit()
    edit.setMaxLength(1024)
    edit.setPlaceholderText(hint)
    edit.setAccessibleName(title)
    if secret:
        edit.setEchoMode(QLineEdit.EchoMode.Password)
    caption.setBuddy(edit)
    pair = stack(gap=6)
    pair.addWidget(caption)
    pair.addWidget(edit)
    container.addLayout(pair)
    return edit


def needs_newer_ios(actual, minimum):
    def parts(version):
        if not isinstance(version, str) or not re.fullmatch(r"[0-9]{1,4}(?:\.[0-9]{1,4}){0,3}", version):
            return ()
        numbers = tuple(int(n) for n in version.split("."))
        return numbers + (0,) * (4 - len(numbers))
    current, required = parts(actual), parts(minimum)
    return bool(current and required and current < required)


def format_bytes(size):
    if size >= 1_000_000:
        return f"{size / 1_000_000:.1f} МБ".replace(".", ",")
    if size >= 1_000:
        return f"{size // 1000} КБ"
    return f"{size} Б"


class Window(QMainWindow):
    def __init__(self, store_factory=Store, devices=device):
        super().__init__()
        self.setWindowTitle("returny")
        self.setWindowIcon(QIcon(app_mark()))
        self.setStyleSheet(STYLE)
        self.resize(960, 724)
        self.setMinimumSize(640, 520)
        self.store_factory = store_factory
        self.store = store_factory()
        self.devices = devices
        self.license = LicenseClient()
        self.account = ""
        self.purchase_history = None
        self.reset_catalog()
        self.search_stop = threading.Event()
        self.temp = DownloadWorkspace()
        self.ipa_path = Path(self.temp.name) / "application.ipa"
        self.busy = False
        self.job = ""
        self.closed = False
        self.finish_lock = threading.Lock()
        self.closing = False
        self.code_dialog = None
        self.paired = None
        self.usb_action = None
        self.rescan_on_return = False
        self.events = Events(self)
        self.events.finished.connect(self._finished)
        self.events.second_factor.connect(self._second_factor)
        self.events.progress.connect(self._progress)
        self.events.search_progress.connect(self._search_progress)
        self.download_timer = QTimer(self)
        self.download_timer.setInterval(350)
        self.download_timer.timeout.connect(self.update_download_progress)
        root = QWidget()
        root.setObjectName("main")
        self.setCentralWidget(root)
        shell = stack(root)
        self.sidebar = Sidebar()
        self.sidebar.guide.clicked.connect(self.open_guide)
        shell.addWidget(self.sidebar)

        self.area = QScrollArea()
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setWidgetResizable(True)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        shell.addWidget(self.area, 1)
        backdrop = Backdrop()
        self.area.setWidget(backdrop)
        backdrop.setAutoFillBackground(False)
        canvas = stack(backdrop)
        canvas.setContentsMargins(26, 22, 26, 22)
        canvas.setSizeConstraint(QLayout.SizeConstraint.SetMinAndMaxSize)
        canvas.addStretch()
        sheet = QFrame()
        sheet.setObjectName("sheet")
        sheet.setMaximumWidth(512)
        sheet.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        center = row(canvas, None, sheet, None)
        center.setStretch(1, 10)
        canvas.addStretch()
        self.outer = stack(sheet, gap=0)
        self.outer.setContentsMargins(36, 28, 36, 26)
        self.symbol = label("")
        self.symbol.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.outer.addWidget(self.symbol)
        self.outer.addSpacing(12)
        self.title = label("", "title")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.outer.addWidget(self.title)
        self.outer.addSpacing(20)
        state = stack(gap=7)
        state.setContentsMargins(0, 0, 0, 14)
        self.feedback = label("", "notice")
        self.feedback.hide()
        state.addWidget(self.feedback)
        self.usb_consent = label(
            'Windows установит <a href="https://apps.microsoft.com/detail/9np83lwlpz9k">приложение Apple</a> '
            'с драйвером USB. Microsoft Store получит код региона компьютера. Нажимая «Установить», вы принимаете '
            '<a href="https://aka.ms/microsoft-store-terms-of-transaction">условия магазина</a> и '
            '<a href="https://aka.ms/microsoft-store-license">лицензию приложения</a>.', "body")
        self.usb_consent.setTextFormat(Qt.TextFormat.RichText)
        self.usb_consent.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.usb_consent.setOpenExternalLinks(True)
        self.usb_consent.hide()
        state.addWidget(self.usb_consent)
        self.usb_action_button = button("", "link")
        self.usb_action_button.clicked.connect(self.recover_usb)
        self.usb_action_button.hide()
        state.addWidget(self.usb_action_button, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.bar = QProgressBar()
        self.bar.setFixedHeight(4)
        self.bar.setTextVisible(False)
        self.bar.hide()
        state.addWidget(self.bar)
        self.cancel_login_button = button("Отменить вход", "link")
        self.cancel_login_button.clicked.connect(self.cancel_login)
        self.cancel_login_button.hide()
        state.addWidget(self.cancel_login_button, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.stop_catalog_button = button("Остановить поиск", "link")
        self.stop_catalog_button.clicked.connect(self.stop_catalog)
        self.stop_catalog_button.hide()
        state.addWidget(self.stop_catalog_button, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.state_widget = QWidget()
        self.state_widget.setLayout(state)
        self.outer.addWidget(self.state_widget)
        self.logout_button = button("Выйти из аккаунта", "link")
        self.logout_button.clicked.connect(self.logout)
        self.form = None
        self.show_login()
        self.outer.addWidget(self.logout_button, alignment=Qt.AlignmentFlag.AlignHCenter)

    def page(self, stage, title, finished=False):
        self.rescan_on_return = False
        self.usb_action = None
        self.usb_consent.hide()
        self.usb_action_button.hide()
        self.sidebar.set_stage(stage, finished)
        kind = "done" if finished else ("account", "library", "device")[stage]
        self.outer.setContentsMargins(36, 18 if stage == 2 else 28, 36, 18 if stage == 2 else 26)
        self.symbol.setPixmap(page_symbol(kind, 48 if stage == 2 else 64))
        self.title.setText(title)
        self.logout_button.setVisible(bool(self.account))
        self.state_widget.hide()
        self.feedback.hide()
        if self.form:
            self.outer.removeWidget(self.form)
            self.form.hide()
            self.form.deleteLater()
        self.form = QWidget()
        self.form_layout = stack(self.form, gap=13)
        if self.account:
            self.form_layout.setContentsMargins(0, 0, 0, 8)
        self.outer.insertWidget(self.outer.indexOf(self.state_widget) + 1, self.form)
        self.area.verticalScrollBar().setValue(0)

    def notice(self, message, error=False):
        self.usb_action = None
        self.usb_consent.hide()
        self.usb_action_button.hide()
        self.feedback.setObjectName("error" if error else "notice")
        self.feedback.style().unpolish(self.feedback)
        self.feedback.style().polish(self.feedback)
        self.feedback.setText(message)
        self.feedback.setVisible(bool(message))
        self.state_widget.setVisible(bool(message))

    def run(self, job, message, operation, on_success, on_error=None):
        if self.busy:
            return
        self.rescan_on_return = False
        self.job = job
        self.busy = True
        self.on_success = on_success
        self.on_error = on_error
        self.notice(message)
        self.form.setDisabled(True)
        self.logout_button.setDisabled(True)
        self.bar.setRange(0, 0)
        self.bar.show()
        self.cancel_login_button.setVisible(job in {"prepare", "login"})
        self.cancel_login_button.setEnabled(True)
        if job == "download":
            self.download_sample = None
            self.download_changed_at = monotonic()
            self.download_retry = False
            self.download_timer.start()

        def work():
            result, error, session_ended = None, None, False
            try:
                result = operation()
            except device.WindowsUSBError as exc:
                error = exc.with_traceback(None)
            except (StoreError, device.DeviceError, PackageError) as exc:
                error = str(exc)
                session_ended = isinstance(exc, StoreSessionEnded)
            except OSError:
                error = "Не удалось выполнить операцию. Проверьте доступ к файлам и свободное место."
            except Exception:
                error = "Не удалось завершить операцию. Повторите попытку или перезапустите returny."
            with self.finish_lock:
                if not self.closed:
                    self.events.finished.emit(result, error, session_ended)

        threading.Thread(target=work, name=f"returny-{job}", daemon=True).start()

    def _finished(self, result, error, session_ended):
        if self.closed:
            return
        cancelled = self.job == "cancel-login"
        self.download_timer.stop()
        self.busy = False
        self.job = ""
        if self.closing:
            self.close()
            return
        self.form.setEnabled(True)
        self.logout_button.setEnabled(True)
        self.bar.hide()
        self.cancel_login_button.hide()
        self.stop_catalog_button.hide()
        self.notice("")
        if cancelled:
            self.store = self.store_factory()
            self.password_edit.setFocus()
        elif error is None:
            self.on_success(result)
        elif session_ended and self.account:
            self.logout()
            self.notice(error, True)
        else:
            if self.on_error:
                self.on_error(str(error))
            else:
                self.notice(str(error), True)
            if isinstance(error, device.WindowsUSBError):
                self.offer_usb_action(error.action)

    def _progress(self, percent):
        if self.job == "install":
            self.bar.setRange(0, 100)
            self.bar.setValue(min(100, max(0, percent)))
            self.notice("Установка на iPhone…")

    def show_login(self):
        self.page(0, "Вход в Apple Account")
        self.account_edit = field(self.form_layout, "Почта или номер телефона")
        self.password_edit = field(self.form_layout, "Пароль", secret=True)
        reveal = self.password_edit.addAction(QIcon(page_symbol("eye", 20)), QLineEdit.ActionPosition.TrailingPosition)
        reveal.setCheckable(True)
        self.reveal_password = reveal
        toggle = self.password_edit.findChild(QToolButton)
        toggle.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        def visibility(visible):
            self.password_edit.setEchoMode(QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password)
            reveal.setIcon(QIcon(page_symbol("eye-off" if visible else "eye", 20)))
            reveal.setText("Скрыть пароль" if visible else "Показать пароль")
            reveal.setToolTip(reveal.text())
            toggle.setAccessibleName(reveal.text())

        reveal.toggled.connect(visibility)
        visibility(False)
        self.form_layout.addSpacing(3)
        self.login_button = button("Войти", "primary")
        self.login_button.clicked.connect(self.login)
        self.password_edit.returnPressed.connect(self.login)
        self.account_edit.returnPressed.connect(self.password_edit.setFocus)
        self.form_layout.addWidget(self.login_button)
        self.usb_check = button("Проверить USB", "link")
        self.usb_check.setIcon(QIcon(page_symbol("usb", 16)))
        self.usb_check.setIconSize(QSize(16, 16))
        self.usb_check.clicked.connect(self.check_usb)
        row(self.form_layout, None, self.usb_check, None)
        self.account_edit.setFocus()

    def open_guide(self):
        path = Path(__file__).resolve().parents[1] / "portal" / "static" / "help.html"
        url = QUrl.fromLocalFile(str(path))
        url.setFragment("windows" if sys.platform == "win32" else "macos")
        if not path.is_file() or not QDesktopServices.openUrl(url):
            QMessageBox.information(self, "Инструкция", "Не удалось открыть инструкцию в браузере.")

    def check_usb(self):
        windows = sys.platform == "win32"

        def inspect():
            phones = self.devices.discover_devices()
            if windows and len(phones) == 1:
                return [self.devices.check_trusted_device(phones[0].udid)]
            return phones

        def found(phones):
            if not phones:
                self.notice(self.no_phone_message())
            elif len(phones) > 1:
                self.notice(f"Устройств по USB: {len(phones)}. Для проверки оставьте подключённым только нужный iPhone.")
            elif windows:
                self.notice(f"{phones[0].name} подключён по USB, доверие подтверждено.")
            else:
                self.notice("Устройство найдено по USB. Можно продолжить вход.")

        self.run("scan", "Проверяем USB…", inspect, found)

    def no_phone_message(self):
        message = "iPhone не найден. Разблокируйте его и проверьте кабель для передачи данных."
        if sys.platform == "win32":
            message += " При первом подключении откройте «Устройства Apple» через «Пуск» и нажмите «Подключить», если появится эта кнопка."
        return message

    def offer_usb_action(self, action):
        labels = {"setup": "Установить «Устройства Apple»", "start": "Запустить службу Apple",
                  "store": "Открыть Microsoft Store",
                  "services": "Как запустить службу Apple", "help": "Помощь с подключением iPhone"}
        self.usb_action = action
        self.usb_consent.setVisible(action == "setup")
        self.usb_action_button.setText(labels[action])
        self.usb_action_button.show()

    def rescan_usb(self):
        if self.busy or self.closed or self.closing:
            return
        if self.sidebar.stage == 0:
            self.check_usb()
        elif self.sidebar.stage == 2 and not self.sidebar.finished:
            self.scan()

    def recover_usb(self):
        action = self.usb_action
        if self.busy or not action:
            return
        if action == "start":
            self.run("usb-service", "Запускаем службу Apple…", self.devices.start_windows_usb_service,
                     lambda _: self.rescan_usb())
            return
        if action == "setup":
            self.run("usb-setup", "Устанавливаем «Устройства Apple»…", self.devices.install_windows_usb_components,
                     lambda _: self.rescan_usb())
            return
        if action == "store":
            urls = ("ms-windows-store://pdp/?ProductId=9NP83LWLPZ9K",
                    "https://apps.microsoft.com/detail/9np83lwlpz9k")
            next_step = "Установите и откройте «Устройства Apple». Выберите iPhone и подтвердите подключение, затем вернитесь в returny."
            failed = "Откройте Microsoft Store и установите «Устройства Apple»."
        else:
            services = action == "services"
            urls = ("https://support.apple.com/ru-ru/102347" if services else "https://support.apple.com/ru-ru/108643",)
            next_step = "После настройки вернитесь в returny и подключите iPhone."
            failed = ("Нажмите Win + R, введите services.msc и запустите Apple Mobile Device Service."
                      if services else "Разблокируйте iPhone и проверьте подключение в «Устройствах Apple».")
        if any(QDesktopServices.openUrl(QUrl(url)) for url in urls):
            self.rescan_on_return = True
            self.notice(next_step)
        else:
            self.notice(failed, True)
            self.offer_usb_action(action)

    def changeEvent(self, event):
        super().changeEvent(event)
        if (event.type() == QEvent.Type.ActivationChange and self.isActiveWindow()
                and self.rescan_on_return):
            self.rescan_on_return = False
            self.rescan_usb()

    def login(self):
        if self.busy:
            return
        if not self.account_edit.text().strip() or not self.password_edit.text():
            self.notice("Введите Apple Account и пароль.", True)
            return
        self.reveal_password.setChecked(False)
        def failed(message):
            self.password_edit.clear()
            self.password_edit.setFocus()
            self.notice(message, True)
        self.run("prepare", "Готовим компоненты для входа. При первом запуске загрузка может занять несколько минут.",
                 self.store.prepare, self._authenticate, failed)

    def _authenticate(self, _):
        account = self.account_edit.text().strip()
        password = self.password_edit.text()
        self.password_edit.clear()
        store = self.store
        self.run("login", "Ожидаем ответ Apple…", lambda: store.login(account, password, self.ask_code), self.logged_in)

    def cancel_login(self):
        if not self.busy or self.job not in {"prepare", "login"}:
            return
        self.job = "cancel-login"
        self.cancel_login_button.setEnabled(False)
        self.password_edit.clear()
        self.notice("Отменяем вход…")
        if self.code_dialog:
            self.code_dialog.reject()
        self.store.close()

    def ask_code(self):
        reply = Queue(maxsize=1)
        if self.closing or self.closed or self.job == "cancel-login":
            return None
        self.events.second_factor.emit(reply)
        return reply.get()

    def _second_factor(self, reply):
        if self.closing or self.closed or self.job == "cancel-login":
            reply.put(None)
            return
        dialog = QDialog(self)
        self.code_dialog = dialog
        dialog.setModal(True)
        dialog.setWindowTitle("Вход в Apple Account")
        dialog.setMinimumWidth(410)
        box = stack(dialog, margin=22, gap=12)
        hint = label("Если Apple показала код подтверждения, его можно ввести здесь. "
                     "Если кода нет, проверьте Apple Account и пароль.")
        box.addWidget(hint)
        code_area = QWidget()
        code = field(stack(code_area), "Код подтверждения Apple", "6 цифр")
        code.setObjectName("verificationCode")
        code.setValidator(QRegularExpressionValidator(QRegularExpression("[0-9]{6}"), code))
        code.setInputMethodHints(Qt.InputMethodHint.ImhDigitsOnly | Qt.InputMethodHint.ImhSensitiveData)
        box.addWidget(code_area)
        code_area.hide()
        back = button("Исправить данные")
        received = button("У меня есть код")
        accept = button("Подтвердить", "primary")
        received.setAutoDefault(False)
        back.setDefault(True)
        accept.hide()
        accept.setEnabled(False)
        def show_input():
            hint.hide()
            received.hide()
            code_area.show()
            back.setDefault(False)
            accept.show()
            accept.setDefault(True)
            code.setFocus()
        received.clicked.connect(show_input)
        code.textChanged.connect(lambda: accept.setEnabled(code.hasAcceptableInput()))
        accept.clicked.connect(dialog.accept)
        back.clicked.connect(dialog.reject)
        row(box, None, back, received, accept)
        back.setFocus()
        confirmed = dialog.exec() == QDialog.DialogCode.Accepted
        reply.put(code.text() if confirmed else None)
        code.clear()
        self.code_dialog = None
        dialog.deleteLater()

    def logged_in(self, account):
        self.account = account
        self.show_library(2)
        self.load_catalog()

    def show_library(self, mode):
        self.page(1, "Восстановить приложение")
        self.library_mode = 0
        self.library_tab = button("Из моих покупок")
        self.id_tab = button("По ID")
        self.catalog_tab = button("Каталог")
        self.library_tab.clicked.connect(self.open_purchases)
        self.id_tab.clicked.connect(lambda: self.select_tab(1))
        self.catalog_tab.clicked.connect(lambda: self.select_tab(2))
        segments = QFrame()
        segments.setObjectName("segments")
        strip = QHBoxLayout(segments)
        strip.setContentsMargins(3, 3, 3, 3)
        strip.setSpacing(2)
        for tab in (self.catalog_tab, self.library_tab, self.id_tab):
            tab.setCheckable(True)
            strip.addWidget(tab, 1)
        self.form_layout.addWidget(segments)
        self.purchase_panel = QWidget()
        list_box = stack(self.purchase_panel, gap=7)
        self.history_search = QLineEdit()
        self.history_search.setPlaceholderText("Найти исчезнувшее приложение")
        self.history_search.setAccessibleName("Найти исчезнувшее приложение в покупках")
        self.history_search.setClearButtonEnabled(True)
        list_box.addWidget(self.history_search)
        self.library = QListWidget()
        self.library.setAccessibleName("Покупки без карточки в App Store")
        self.library.setIconSize(QSize(29, 29))
        self.library.setMinimumHeight(144)
        self.library.setMaximumHeight(228)
        self.library.currentRowChanged.connect(self.update_download)
        list_box.addWidget(self.library)
        self.retry_btn = button("Обновить", "link")
        self.history_count = label("", "meta")
        self.history_help = button("История в Apple ↗", "link")
        self.history_help.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://reportaproblem.apple.com/")))
        self.retry_btn.clicked.connect(self.load_history)
        row(list_box, self.history_count, None, self.history_help, self.retry_btn)
        self.form_layout.addWidget(self.purchase_panel)
        self.id_panel = QWidget()
        id_box = stack(self.id_panel, gap=9)
        self.id_edit = field(id_box, "Ссылка App Store или ID")
        self.form_layout.addWidget(self.id_panel)
        self.catalog_panel = QWidget()
        catalog_box = stack(self.catalog_panel, gap=8)
        self.catalog_selector = ChoiceBox()
        self.catalog_selector.setAccessibleName("Приложение из каталога")
        self.catalog_selector.setIconSize(QSize(26, 26))
        self.catalog_selector.currentIndexChanged.connect(self.select_catalog_group)
        catalog_box.addWidget(self.catalog_selector)
        self.catalog_result = QFrame()
        self.catalog_result.setObjectName("card")
        result_row = QHBoxLayout(self.catalog_result)
        result_row.setContentsMargins(16, 14, 16, 14)
        result_row.setSpacing(13)
        self.catalog_art = label("")
        self.catalog_art.setFixedSize(46, 46)
        result_row.addWidget(self.catalog_art)
        copy = stack(gap=3)
        self.catalog_title = label("", "section")
        self.catalog_detail = label("", "meta")
        copy.addWidget(self.catalog_title)
        copy.addWidget(self.catalog_detail)
        result_row.addLayout(copy, 1)
        catalog_box.addWidget(self.catalog_result)
        self.catalog_check = button("", "primary")
        self.catalog_check.clicked.connect(self.catalog_action)
        catalog_box.addWidget(self.catalog_check)
        self.sber_install_options = button("Способы установки от Сбера ↗", "link")
        self.sber_install_options.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl("https://www.sberbank.ru/ru/person/sberbank-online")))
        catalog_box.addWidget(self.sber_install_options)
        self.populate_catalog()
        self.form_layout.addWidget(self.catalog_panel)
        self.download_button = button("Загрузить", "primary")
        self.download_button.clicked.connect(self.download)
        self.id_edit.textChanged.connect(self.update_download)
        self.id_edit.returnPressed.connect(self.download)
        self.form_layout.addWidget(self.download_button)
        self.form_layout.addWidget(label("Если рядом с приложением в покупках на iPhone есть значок облака, нажмите его для загрузки.", "meta"))
        self.select_tab(mode)
        self.history_search.textChanged.connect(self.filter_history)
        self.populate_history()

    def open_purchases(self):
        self.select_tab(0)
        if self.purchase_history is None:
            self.load_history()

    def select_tab(self, index):
        if index != self.library_mode and not self.busy:
            self.notice("")
        self.library_mode = index
        self.purchase_panel.setVisible(index == 0)
        self.id_panel.setVisible(index == 1)
        self.catalog_panel.setVisible(index == 2)
        self.download_button.setVisible(index != 2)
        for i, option in enumerate((self.library_tab, self.id_tab, self.catalog_tab)):
            option.setChecked(i == index)
            option.setObjectName("segmentOn" if i == index else "segment")
            option.style().unpolish(option)
            option.style().polish(option)
        self.update_download()

    def update_download(self, *_):
        if self.library_mode == 0:
            item = self.library.currentItem()
            enabled = item is not None and not item.isHidden() and bool(item.flags() & Qt.ItemFlag.ItemIsEnabled)
        elif self.library_mode == 1:
            enabled = bool(self.id_edit.text().strip())
        else:
            enabled = False
        self.download_button.setEnabled(enabled)

    def reset_catalog(self):
        self.catalog_searches = None
        self.catalog_key = None

    def load_catalog(self):
        def loaded(groups):
            self.catalog_searches = {group.key: CatalogSearch(group) for group in groups}
            self.catalog_key = next(iter(self.catalog_searches), None)
            self.populate_catalog()
        self.run("storefront", "Проверяем, какие выпуски исчезли из App Store вашего региона…",
                 self.store.recovery_catalog, loaded)

    def populate_catalog(self):
        if self.catalog_searches:
            self.catalog_searches = {key: search for key, search in self.catalog_searches.items() if search.group.releases}
            if self.catalog_key not in self.catalog_searches:
                self.catalog_key = next(iter(self.catalog_searches), None)
        with QSignalBlocker(self.catalog_selector):
            self.catalog_selector.clear()
            for search in (self.catalog_searches or {}).values():
                group = search.group
                self.catalog_selector.addItem(group_icon(group), group.title, group.key)
            self.catalog_selector.setCurrentIndex(self.catalog_selector.findData(self.catalog_key))
        self.render_catalog()

    @property
    def catalog_search(self):
        return self.catalog_searches.get(self.catalog_key) if self.catalog_searches else None

    def select_catalog_group(self):
        self.catalog_key = self.catalog_selector.currentData()
        self.notice("")
        self.render_catalog()

    def render_catalog(self):
        search = self.catalog_search
        self.catalog_selector.setVisible(search is not None)
        if search is None:
            self.catalog_art.hide()
            self.catalog_detail.hide()
            self.sber_install_options.hide()
            self.catalog_title.setText("В каталоге нет выпусков, исчезнувших из вашего App Store.")
            self.catalog_result.setVisible(self.catalog_searches is not None)
            self.catalog_check.setText("Обновить каталог")
            self.catalog_check.show()
            return
        offer = search.offer
        title = detail = ""
        action = "Проверить доступность"
        if offer:
            title = offer.title
            icon = catalog_icon(offer.item_id, title)
            self.catalog_art.setPixmap(icon.pixmap(QSize(46, 46), self.devicePixelRatioF()))
            detail = f"Версия {offer.version}" if offer.version else "Доступно для загрузки"
            action = "Загрузить"
        elif search.exhausted:
            title = "Доступных выпусков нет"
            action = "Проверить снова"
        elif search.next_index:
            action = "Продолжить поиск"
        self.catalog_art.setVisible(offer is not None)
        self.catalog_title.setText(title)
        self.catalog_detail.setText(detail)
        self.catalog_detail.setVisible(bool(detail))
        self.catalog_result.setVisible(bool(title))
        self.sber_install_options.setVisible(search.group.key == "sber" and search.exhausted)
        self.catalog_check.setText(action)
        self.catalog_check.show()

    def catalog_action(self):
        if self.busy:
            return
        search = self.catalog_search
        if search is None:
            self.load_catalog()
        elif search.offer:
            self.download_by_id(search.offer.item_id)
        else:
            if search.exhausted:
                self.catalog_searches[self.catalog_key] = CatalogSearch(search.group)
                self.render_catalog()
            self.start_catalog_search()

    def start_catalog_search(self):
        self.search_stop.clear()
        self.catalog_check.hide()
        search, store = self.catalog_search, self.store

        def failed(message):
            self.render_catalog()
            self.catalog_check.setText("Продолжить поиск")
            self.notice(message, True)

        self.run("catalog", "Ищем доступный выпуск…",
                 lambda: search.find(store, self.search_stop, self.events.search_progress.emit),
                 lambda _: self.populate_catalog(), failed)
        self.stop_catalog_button.setEnabled(True)
        self.stop_catalog_button.show()

    def _search_progress(self, current, total):
        if self.job == "catalog" and not self.closing and not self.search_stop.is_set():
            self.notice(f"Проверяем выпуск {current} из {total}…")

    def stop_catalog(self):
        if self.job == "catalog":
            self.search_stop.set()
            self.stop_catalog_button.setEnabled(False)
            self.notice("Завершаем текущую проверку…")

    def load_history(self):
        def loaded(purchases):
            self.purchase_history = purchases
            self.populate_history()
        self.run("history", "Ищем покупки, которых больше нет в App Store вашего региона…", self.store.all_purchases, loaded)

    def populate_history(self):
        previous = self.library.currentItem()
        selected_id = previous.data(Qt.ItemDataRole.UserRole) if previous else None
        self.library.clear()
        selected_row = -1
        for index, purchase in enumerate(self.purchase_history or []):
            app_id = purchase["id"]
            name = purchase.get("name") or purchase.get("bundle_id") or app_id
            platforms = purchase.get("platforms") or ["unknown"]
            compatible = "iphone" in platforms or "unknown" in platforms
            item = QListWidgetItem(name if compatible else f"{name} · для других устройств")
            item.setIcon(catalog_icon(app_id, name))
            item.setData(Qt.ItemDataRole.UserRole, app_id)
            details = [f"App Store ID {app_id}"]
            if purchase.get("purchased"):
                details.append(purchase["purchased"])
            item.setToolTip(" · ".join(details))
            if not compatible:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
            elif app_id == selected_id:
                selected_row = index
            self.library.addItem(item)
        self.library.setCurrentRow(selected_row)
        self.filter_history()

    def filter_history(self, *_):
        purchases = self.purchase_history or []
        query = self.history_search.text().strip()
        visible = 0
        for index, purchase in enumerate(purchases):
            match = not query or matches_purchase(purchase, query)
            self.library.item(index).setHidden(not match)
            visible += int(match)
        current = self.library.currentItem()
        if current and current.isHidden():
            self.library.setCurrentRow(-1)
        if self.purchase_history is None:
            status = ""
        elif not visible:
            status = "Совпадений нет" if query else "Исчезнувших приложений в истории не найдено"
        else:
            status = f"{visible} из {len(purchases)}" if query else f"Всего {visible}"
        self.history_count.setText(status)
        self.history_help.setVisible(not visible)
        self.update_download()

    def download(self):
        if self.busy or not self.download_button.isEnabled():
            return
        source = (self.library.currentItem().data(Qt.ItemDataRole.UserRole)
                  if self.library_mode == 0 else self.id_edit.text())
        self.download_by_id(source)

    def _show_credits_dialog(self, tariffs, server_url):
        dialog = QDialog(self)
        dialog.setModal(True)
        dialog.setWindowTitle("Пополнение баланса")
        dialog.setMinimumWidth(420)
        box = stack(dialog, margin=22, gap=12)
        box.addWidget(label("Для загрузки приложения нужны кредиты. Выберите тариф:"))
        for t in tariffs:
            credits_text = "Безлимит" if t["credits"] == -1 else f"{t['credits']} восстановл."
            btn = button(f"{t['name']} — {t['price']}₽ ({credits_text})", "primary")
            url = server_url.rstrip("/") + "/credits?tariff=" + t["id"]
            btn.clicked.connect(lambda checked, u=url: (QDesktopServices.openUrl(QUrl(u)), dialog.accept()))
            box.addWidget(btn)
        cancel = button("Отмена")
        cancel.clicked.connect(dialog.reject)
        box.addWidget(cancel)
        dialog.exec()

    def _check_license_before_download(self, app_id, app_name=""):
        if not self.license.is_registered:
            dialog = QDialog(self)
            dialog.setModal(True)
            dialog.setWindowTitle("Регистрация returny")
            dialog.setMinimumWidth(420)
            box = stack(dialog, margin=22, gap=12)
            box.addWidget(label("Для загрузки приложений нужна регистрация. Укажите email для чеков:"))
            email_edit = field(box, "Email")
            register = button("Зарегистрироваться", "primary")
            cancel = button("Отмена")

            def do_register():
                email = email_edit.text().strip()
                if not email or "@" not in email:
                    return
                try:
                    self.license.register(email)
                    dialog.accept()
                except LicenseError as exc:
                    if "уже зарегистрировано" in str(exc).lower():
                        try:
                            self.license.auth()
                            dialog.accept()
                        except LicenseError as e2:
                            QMessageBox.warning(dialog, "Ошибка", str(e2))
                    else:
                        QMessageBox.warning(dialog, "Ошибка", str(exc))

            register.clicked.connect(do_register)
            email_edit.returnPressed.connect(do_register)
            cancel.clicked.connect(dialog.reject)
            row(box, cancel, None, register)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return False
        try:
            self.license.check_and_spend(app_id, app_name)
            return True
        except NeedCredits as exc:
            self._show_credits_dialog(exc.tariffs, exc.server_url)
            return False
        except LicenseError as exc:
            self.notice(str(exc), True)
            return False

    def download_by_id(self, source):
        try:
            app_id = parse_app_id(source)
        except PackageError as exc:
            self.notice(str(exc), True)
            return

        if self.license.server_url and not self._check_license_before_download(app_id):
            return

        def retrieve():
            self.ipa_path.unlink(missing_ok=True)
            try:
                path = self.store.download(app_id, self.ipa_path)
                return read_package(path)
            except Exception as exc:
                self.ipa_path.unlink(missing_ok=True)
                if isinstance(exc, StoreOfferDeclined):
                    return exc
                raise

        def received(result):
            if isinstance(result, StoreOfferDeclined):
                if result.code == "listed" and self.purchase_history is not None:
                    self.purchase_history = [row for row in self.purchase_history if row["id"] != app_id]
                    self.populate_history()
                active = self.catalog_search
                active_offer = active.offer if active else None
                for search in (self.catalog_searches or {}).values():
                    if result.code == "listed":
                        search.remove_listed(app_id)
                    else:
                        search.decline(app_id)
                if result.code == "listed":
                    self.populate_catalog()
                if active_offer and active_offer.item_id == app_id:
                    self.render_catalog()
                    if self.library_mode == 2 and not active.exhausted:
                        self.start_catalog_search()
                        return
                self.notice(str(result), True)
            else:
                self.show_install(result)

        self.run("download", "Запрашиваем приложение у Apple…",
                 retrieve, received)

    def update_download_progress(self):
        if self.job != "download" or self.closing:
            return
        stage, size, total = self.store.download_progress()
        now = monotonic()
        previous = self.download_sample
        if previous != (stage, size):
            if stage == "transfer" and previous and previous[0] == "transfer" and size < previous[1]:
                self.download_retry = True
            self.download_sample = (stage, size)
            self.download_changed_at = now
        percent = None
        if stage == "verify" or self.ipa_path.is_file():
            message = "Проверяем приложение…"
        elif total > 0 and size == total:
            message = "Готовим приложение к установке…"
        elif stage in {"transfer", "parallel"}:
            message = "Повторная загрузка" if self.download_retry else "Загружаем приложение"
            if now - self.download_changed_at >= 15:
                message = "Ждём данные от сервера"
            if total > 0:
                percent = size * 100 // total
                message += f" · {format_bytes(size)} из {format_bytes(total)} · {percent}%"
            elif size > 0:
                message += f" · {format_bytes(size)}"
            else:
                message += "…"
        else:
            message = "Запрашиваем приложение у Apple…"
        self.bar.setRange(0, 100 if percent is not None else 0)
        if percent is not None:
            self.bar.setValue(percent)
        if self.feedback.text() != message:
            self.notice(message)

    def show_install(self, package):
        self.package = package
        self.paired = None
        self.page(2, "Установка на iPhone")
        summary = card(self.form_layout)
        summary.addWidget(label(package.name, "section"))
        details = f"Версия {package.version}  ·  {package.size / 1048576:.1f} МБ"
        if package.min_os:
            details += f"  ·  iOS {package.min_os} и новее"
        summary.addWidget(label(details, "meta"))
        self.form_layout.addWidget(label("iPhone по USB", "field"))
        self.phones = ChoiceBox()
        self.phones.setAccessibleName("Выберите iPhone по USB")
        self.scan_button = button("Обновить")
        self.scan_button.clicked.connect(self.scan)
        line = row(self.form_layout, self.phones, self.scan_button)
        line.setStretch(0, 1)
        self.pair_button = button("Подключиться к iPhone")
        self.pair_button.clicked.connect(self.pair)
        self.form_layout.addWidget(self.pair_button)
        account = stack(gap=3)
        self.form_layout.addLayout(account)
        self.same_account = QCheckBox("Этот аккаунт выбран в «Контент и покупки» на iPhone")
        account.addWidget(self.same_account)
        account_label = label(self.account, "meta")
        account_label.setContentsMargins(26, 0, 0, 0)
        account.addWidget(account_label)
        self.install_button = button("Установить", "primary")
        self.install_button.clicked.connect(self.install)
        self.form_layout.addWidget(self.install_button)
        self.add_next_release()
        back = button("Выбрать другое приложение", "link")
        back.clicked.connect(self.back_to_library)
        row(self.form_layout, back, None)
        self.same_account.toggled.connect(self.update_install)
        self.phones.currentIndexChanged.connect(self.selection_changed)
        self.scan()

    def scan(self):
        self.paired = None
        self.phones.clear()
        self.pair_button.setEnabled(False)
        self.update_install()
        def found(phones):
            for phone in phones:
                self.phones.addItem(phone.name, phone.udid)
            if not phones:
                self.phones.setPlaceholderText("Устройства не найдены")
                self.notice(self.no_phone_message() + " Затем нажмите «Обновить».")
            self.selection_changed()
        self.run("scan", "Ищем iPhone…", self.devices.discover_devices, found)

    def selection_changed(self, *_):
        self.paired = None
        self.pair_button.show()
        self.pair_button.setEnabled(bool(self.phones.currentData()))
        self.same_account.setChecked(False)
        self.update_install()

    def pair(self):
        udid = self.phones.currentData()
        if not udid:
            return
        def connected(phone):
            if needs_newer_ios(getattr(phone, "os_version", ""), self.package.min_os):
                if self.library_mode == 2 and self.catalog_search.offer:
                    self.find_next_release()
                    if self.catalog_search.exhausted:
                        self.notice(f"Для этого выпуска нужна iOS {self.package.min_os} или новее.", True)
                else:
                    self.notice(f"Для этого выпуска нужна iOS {self.package.min_os} или новее.", True)
                return
            self.paired = phone
            self.phones.setItemText(self.phones.currentIndex(), phone.name)
            self.pair_button.hide()
            self.update_install()
        self.run("pair", "Подключаемся к iPhone. Если появится запрос, нажмите «Доверять».",
                 lambda: self.devices.pair_device(udid), connected)

    def update_install(self, *_):
        self.install_button.setEnabled(bool(self.paired and self.paired.udid == self.phones.currentData()
                                            and self.same_account.isChecked()))

    def install(self):
        if not self.install_button.isEnabled() or self.busy:
            return
        udid = self.paired.udid
        def failed(message):
            self.paired = None
            self.pair_button.setEnabled(True)
            self.selection_changed()
            self.notice(message, True)
        self.run("install", "Передаём приложение на iPhone…",
                 lambda: self.devices.install_ipa(udid, self.ipa_path, self.events.progress.emit),
                 self.installed, failed)

    def installed(self, _):
        cleanup_failed = not self.remove_download()
        self.page(2, "Приложение установлено", finished=True)
        if cleanup_failed:
            self.notice("Временный файл занят. returny повторит удаление при выходе.")
        summary = card(self.form_layout)
        summary.addWidget(label(self.package.name, "section"))
        summary.addWidget(label(f"{self.paired.name}  ·  версия {self.package.version}", "body"))
        another = button("Выбрать ещё приложение", "primary")
        another.clicked.connect(self.back_to_library)
        self.form_layout.addWidget(another)
        self.add_next_release()

    def add_next_release(self):
        if self.library_mode == 2 and self.catalog_search.offer and self.catalog_search.has_later_candidates:
            self.next_release = button("Найти другой выпуск", "link")
            self.next_release.clicked.connect(self.find_next_release)
            self.form_layout.addWidget(self.next_release)

    def find_next_release(self):
        search = self.catalog_search
        offer = search.offer
        if self.busy or not offer or not self.back_to_library():
            return
        search.decline(offer.item_id)
        self.render_catalog()
        if not search.exhausted:
            self.start_catalog_search()

    def remove_download(self):
        try:
            self.ipa_path.unlink(missing_ok=True)
        except OSError:
            return False
        return True

    def back_to_library(self):
        if not self.remove_download():
            self.notice("Временный файл занят. Закройте использующую его программу и попробуйте ещё раз.", True)
            return False
        self.paired = None
        self.show_library(self.library_mode)
        return True

    def clear_purchase_history(self):
        self.purchase_history = None
        self.search_stop.set()
        self.reset_catalog()
        if self.sidebar.stage == 1:
            self.library.clear()
            self.history_search.clear()

    def logout(self):
        if self.busy:
            return
        self.store.close()
        self.store = self.store_factory()
        cleaned = self.remove_download()
        self.account = ""
        self.clear_purchase_history()
        self.paired = None
        self.show_login()
        if not cleaned:
            self.notice("Вы вышли из аккаунта. Временный файл занят, удаление повторится при закрытии returny.", True)

    def closeEvent(self, event):
        if self.busy and self.job in {"install", "pair"}:
            self.notice("Дождитесь ответа от iPhone, затем закройте окно.")
            event.ignore()
            return
        self.closing = True
        if self.code_dialog:
            self.code_dialog.reject()
        self.store.close()
        self.clear_purchase_history()
        if self.busy and self.job != "usb-setup":
            # The worker might still hold an open IPA, especially on Windows.
            # Its queued finished signal re-enters closeEvent once it releases it.
            self.notice("Завершаем сеанс…")
            event.ignore()
            return
        try:
            self.temp.cleanup()
        except OSError:
            self.closing = False
            self.account = ""
            self.store = self.store_factory()
            self.show_login()
            self.notice(f"Не удалось удалить временные файлы в {self.temp.name}. Закройте использующую их программу и повторите выход.", True)
            event.ignore()
            return
        # The Windows installer can outlive the window and never opens the IPA.
        with self.finish_lock:
            self.closed = True
        event.accept()


def main():
    cli = argparse.ArgumentParser(description="returny")
    cli.add_argument("--self-check", action="store_true", help="Check the packaged local dependencies")
    cli.add_argument("--screenshot", type=Path, help="Save the initial window for visual verification")
    cli.add_argument("--license-server", type=str, default="", help="License server URL")
    args = cli.parse_args()
    if args.license_server:
        import desktop.licensing as _lic
        _lic._DEFAULT_SERVER = args.license_server
    app = QApplication(sys.argv[:1])
    app.setApplicationName("returny")
    app.setFont(font(15))
    if args.self_check:
        store = Store()
        try:
            store.ready()
        finally:
            store.close()
        print("returny: store helper, USB backend and Qt available.", flush=True)
    window = Window()
    if args.screenshot or args.self_check:
        window.show()
        app.processEvents()
        if args.screenshot and not window.grab().save(str(args.screenshot)):
            raise SystemExit("Could not write screenshot")
        window.close()
        return 0
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
