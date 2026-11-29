# Бесплатный стенд returny

[Лендинг](https://arseniyandrianof-max.github.io/returny-test/) · [Миниапп](https://arseniyandrianof-max.github.io/returny-test/mini.html) · [Скачать для Windows или Mac](https://arseniyandrianof-max.github.io/returny-test/download.html)

С лендинга можно сразу скачать returny или пройти тестовый заказ за 0 ₽ через миниапп. В обоих случаях открывается общая страница с ZIP для Windows x64 и двумя DMG для Mac на M-серии и Intel. Для скачивания достаточно ссылки. Оплата, оформление заказов в SQLite и проверка уведомлений ЮKassa тестируются отдельно в [портале](../README.md). С телефона ссылку на страницу скачивания можно переслать на компьютер.

Инструкция по USB доступна с лендинга, миниаппа и страницы скачивания. При экспорте [файл справки](../static/help.html) без изменений копируется в `help.html`. Прямые ссылки на разделы — `help.html#windows`, `help.html#macos` и `help.html#install`. Этот же файл можно открыть локально в браузере.

## Как обновить

Из корня основного репозитория запустите тесты и соберите файлы в новую пустую папку.

```sh
python -m unittest portal.staging.test_build -v
python -m portal.staging.build --output build/zero-stand --windows-url https://github.com/arseniyandrianof-max/returny-test/releases/download/v1.1.2/returny-1.1.2-Windows-x64.zip
```

Загрузите ZIP и оба DMG в релизы [публичного репозитория](https://github.com/arseniyandrianof-max/returny-test). Экспортёр использует репозиторий из `--windows-url` для всех трёх файлов. Версии Windows и Mac задаются отдельно в `build.py` и должны совпадать с тегами релизов и манифестами SHA-256 в `packaging/releases`.

Обновите корень ветки `main` публичного репозитория файлами экспорта, включая `.nojekyll`. После публикации GitHub Pages проверьте все три ссылки без входа в GitHub. Для остановки раздачи отключите Pages и отдельно снимите установочные файлы с публичных релизов.

## Трафик и расходы

Посетители получают готовые файлы. Поиск и переход через подтверждение выполняются браузером. Стенд не запускает вычисления, не обращается к платёжному API, не принимает данные аккаунтов и не отправляет статистику установок. CSP на каждой странице ограничивает скрипты своим доменом и запрещает сетевые API и отправку форм. Публичную ссылку на скачивание можно пересылать.

Для публичного проекта используется бесплатный GitHub Pages. Для самих страниц действует мягкий лимит трафика 100 ГБ в месяц, возможны ответы 429 и временная недоступность. ZIP и DMG раздаются через GitHub Releases, для которого GitHub не ограничивает суммарную полосу скачивания. Продажи через боевой магазин требуют отдельного размещения. [Лимиты Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits) · [Распространение бинарных файлов](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github#distributing-large-binaries)
