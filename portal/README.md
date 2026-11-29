# Витрина и заказы returny

Один сервер обслуживает лендинг, страницу заказа, миниапп и админку. Десктоп обращается к Apple с компьютера клиента. Веб-сервер работает с заказом на загрузку программы returny. Успешная оплата открывает дистрибутив. Доступность банковского приложения для Apple Account проверяется позже на компьютере.

Публичная страница загрузки предлагает returny 1.1.3 для Mac и 1.1.2 для Windows. [Скачать со стенда](https://arseniyandrianof-max.github.io/returny-test/download.html)

## Локальная проверка за пять минут

Скачайте [Windows ZIP 1.1.2](https://github.com/arseniyandrianof-max/returny-test/releases/tag/v1.1.2) и два [Mac DMG 1.1.0](https://github.com/arseniyandrianof-max/returny-test/releases/tag/v1.1.0) в `build/releases`. Оставьте исходные имена файлов. С настроенным GitHub CLI выполните из корня проекта следующие команды.

```sh
gh release download v1.1.2 --repo arseniyandrianof-max/returny-test --pattern '*.zip' --dir build/releases
gh release download v1.1.0 --repo arseniyandrianof-max/returny-test --pattern '*.dmg' --dir build/releases
```

Понадобится Python 3.12. Для локального демо дополнительные пакеты не нужны. В новом терминале из корня проекта выполните команды для своей системы. Сгенерированный ключ скопируйте в форму входа админки на этом же компьютере.

**Windows PowerShell**

```powershell
$env:RETURNY_ADMIN_TOKEN = py -3.12 -c "import secrets; print(secrets.token_urlsafe(32))"
Write-Output $env:RETURNY_ADMIN_TOKEN
py -3.12 -m portal.backend
```

**macOS**

```sh
export RETURNY_ADMIN_TOKEN="$(python3.12 -c 'import secrets; print(secrets.token_urlsafe(32))')"
echo "$RETURNY_ADMIN_TOKEN"
python3.12 -m portal.backend
```

| Страница | Что проверить |
|---|---|
| [Лендинг](http://127.0.0.1:8765/) | Выберите Windows, создайте демозаказ и сохраните его секретный код. Цена демо — 299 ₽. |
| [Мой заказ](http://127.0.0.1:8765/order) | Откройте созданный заказ, подтвердите тестовую оплату и скачайте ZIP. После закрытия вкладки заказ можно открыть по сохранённому коду. |
| [Миниапп](http://127.0.0.1:8765/mini) | Найдите Сбер по названию или ID, раскройте его выпуски, во вкладке «Заказ» проверьте статус по тому же коду. |
| [Админка](http://127.0.0.1:8765/admin) | Войдите с ключом из терминала, откройте заказ, измените этап и сохраните заметку. В другом окне проверьте обновление. |

Демо работает на loopback. Его кнопка подтверждения меняет запись в локальной SQLite. Если папка со сборками пуста, каталог работает, а оформление заказа закрыто. Для проверки бэкенда на фикстурах файлы релиза не требуются.

```sh
python -m unittest portal.backend.test_portal -v
```

## Развёртывание на стенде

Приложение использует WSGI и SQLite. Для первой установки достаточно одного Linux-хоста с постоянным диском. Подготовьте домен с HTTPS, приватный каталог с тремя дистрибутивами из релиза и отдельную базу для каждого магазина и режима. Контрольные суммы опубликованы в [манифестах выпусков](../packaging/releases/). Для сборки Windows используйте файл версии 1.1.2, для DMG — строки Apple Silicon и Intel из версии 1.1.0. На Linux их можно сверить через `sha256sum -c` из каталога со сборками, передав абсолютный путь к манифесту.

| Переменная окружения | Значение |
|---|---|
| `RETURNY_MODE` | `demo` для локальной демонстрации, `test` для тестового магазина, `live` для боевого. |
| `RETURNY_PUBLIC_URL` | Полный HTTPS-адрес этого стенда без пути. Должен совпадать с Host внешних запросов. |
| `RETURNY_PRICE_RUB` | Цена, согласованная продавцом, в рублях. Обязательна для test/live. |
| `RETURNY_ADMIN_TOKEN` | Случайный секрет оператора длиной от 32 символов. При ротации обновите окружение сервера. MVP использует один общий ключ. |
| `YOOKASSA_SHOP_ID`, `YOOKASSA_SECRET_KEY` | Реквизиты соответствующего магазина, доступные только серверу. |
| `RETURNY_RECEIPT_VAT_CODE` | Задаётся при передаче данных чека через API. При таком режиме форма запросит email, а сервер отправит его ЮKassa. Сверьте код ставки и параметры позиции `full_payment/service` со схемой чеков вашего магазина. |
| `RETURNY_SUPPORT_URL`, `RETURNY_TERMS_URL`, `RETURNY_PRIVACY_URL` | Действующие HTTPS-ссылки продавца на поддержку, условия и политику данных. Заполните перед публичным запуском. |
| `RETURNY_DB`, `RETURNY_RELEASE_DIR` | Путь к SQLite и каталог дистрибутивов. В образе по умолчанию `/data/orders.sqlite3` и `/releases`. |

Передайте секреты через окружение хоста или менеджер секретов. Пример для Linux с Docker и Caddy на том же хосте. Файл окружения доступен владельцу. Укажите свой абсолютный каталог сборок. Том базы сохраняется при замене контейнера.

```sh
docker build -f portal/Dockerfile -t returny-portal .
docker volume create returny-test-data
docker run -d --name returny-test --restart unless-stopped --network host \
  --env-file /etc/returny/test.env \
  --mount source=returny-test-data,target=/data \
  --mount type=bind,source=/srv/returny/releases,target=/releases,readonly \
  returny-portal waitress-serve --listen=127.0.0.1:8765 --threads=12 \
  --max-request-body-size=32768 --trusted-proxy=127.0.0.1 \
  --trusted-proxy-count=1 --trusted-proxy-headers=x-forwarded-for \
  --call portal.backend.app:create_app
```

Caddy принимает HTTPS на домене продавца. Замените имя ниже своим доменом. Сохраните исходный Host. При другой топологии укажите фактический доверенный адрес прокси, чтобы лимиты запросов работали отдельно для каждого клиента. Пути выдачи файлов и заголовки авторизации содержат временные секреты и должны быть исключены из журналов доступа.

```caddy
returny.example.com {
    reverse_proxy 127.0.0.1:8765
}
```

В личном кабинете тестового магазина укажите входящие уведомления на `https://ВАШ-ДОМЕН/api/yookassa/webhook` для событий `payment.succeeded`, `payment.canceled` и `refund.succeeded`. Сумма, валюта, получатель, режим и связь с заказом проверяются по API провайдера. Повтор запроса создания использует тот же ключ идемпотентности. Полный возврат закрывает выдачу следующих копий, частичный сохраняет доступ. Административный этап «Обработан» относится к работе команды и не меняет подтверждение оплаты. [Проверка уведомлений](https://yookassa.ru/developers/using-api/webhooks) · [Тестовые платежи](https://yookassa.ru/developers/payment-acceptance/testing-and-going-live/testing)

Для Telegram настройте в BotFather у своего бота Main Mini App или кнопку меню с URL `https://ВАШ-ДОМЕН/mini`. Откройте её из Telegram на iPhone и на Android. Миниапп показывает каталог, инструкцию и статус по секретному коду. Платёж ЮKassa оформляется в самостоятельной веб-витрине. Продажи цифровых услуг внутри Telegram используют Stars. [Настройка Mini Apps](https://core.telegram.org/bots/webapps) · [Правила платежей Telegram](https://core.telegram.org/bots/payments-stars)

## Приёмка перед трафиком

1. На стенде проведите заказ тестовой картой ЮKassa. Проверьте возврат в браузер, статус в миниаппе, выдачу файла, отмену и полный возврат через кабинет магазина.
2. На чистых Windows x64 и Mac откройте дистрибутив именно после загрузки из браузера. Проверьте предупреждения системы, подключение к iPhone, вход в аккаунт с известной покупкой, установку и первый запуск на телефоне. Тестовые DMG имеют локальную подпись без нотарификации.
3. Определите цену, реквизиты продавца, поддержку и настройки чека. Для боевого магазина используйте отдельные ключи и базу. Настройте резервное копирование SQLite методом online backup, восстановите копию на тестовой машине.
