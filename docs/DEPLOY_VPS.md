# Развёртывание Inventory на VPS

Один Docker Compose запускает Caddy, FastAPI и PostgreSQL 16. Caddy получает
сертификат для домена и направляет сайт и API в один FastAPI-контейнер.
PostgreSQL хранит данные в томе `inventory-db`. Наружу публикуются только
HTTP и HTTPS. В корне сайта открывается форма входа.

## 1. Подготовить сервер

1. Установите Docker Engine с плагином Compose. Проверьте командами
   `docker version` и `docker compose version`.
2. В DNS укажите IP VPS для домена склада, например `inventory.example.com`.
   Если задана AAAA-запись, она должна указывать на этот же сервер по IPv6.
   Откройте TCP-порты 80 и 443 и освободите их от других прокси.
3. Передайте и распакуйте архив проекта в отдельный каталог. Все команды ниже
   выполняются из этого каталога. Сохраните тот же каталог и имя Compose-проекта
   при последующих обновлениях, чтобы продолжить использовать существующий том.

```sh
tar -xzf inventory-vps.tar.gz
cd inventory
```

Настройте окружение. Две команды `openssl` выдают два независимых значения.

```sh
cp -n .env.vps.example .env.vps
chmod 600 .env.vps
openssl rand -hex 32
openssl rand -hex 32
```

Впишите в `.env.vps` домен без `https://` и полученные значения
`JWT_SECRET_KEY` и `POSTGRES_PASSWORD`. Храните этот файл вместе с защищённой
резервной копией конфигурации. Менять пароль уже созданного тома PostgreSQL
нужно и в PostgreSQL, и в конфигурации приложения.

```sh
docker compose --env-file .env.vps config --quiet
docker compose --env-file .env.vps up -d --build --wait db api
```

API применяет миграции Alembic при запуске. Последняя команда поднимает базу
и API без публикации сайта, чтобы сначала подготовить данные.

## 2. Подготовить данные

### Чистый склад

Создайте первого администратора. Команда выдаст временный пароль.

```sh
docker compose --env-file .env.vps exec api python -m app.cli.create_admin \
  --login admin_01 --full-name "Администратор склада"
```

После запуска сайта администратор войдёт, установит постоянный пароль,
сохранит резервный код и создаст отдельные аккаунты работников в разделе
«Пользователи».

### Перенос существующей SQLite

Если нужны текущие товары, полки, остатки и аккаунты, импортируйте снимок SQLite
**в пустую PostgreSQL до создания первого администратора**. Приложение переносит
также заказы и журнал, если они уже есть в исходной базе. Существующие пароли
и подтверждённые резервные коды сохраняются. После переноса пользователи входят
заново. Историю складских действий, которые до появления журнала нигде не
фиксировались, восстановить из остатков невозможно.

Перед финальным снимком остановите запись в старый склад и синхронизируйте
очереди мобильных клиентов, если они уже используются. Снимок SQLite можно
сделать на исходном компьютере командой `sqlite3 sql_app.db ".backup 'inventory.sqlite3'"`.
Передайте снимок на VPS по SSH отдельно от архива проекта. Файл содержит
складские данные и хеши паролей. Следующий пример предполагает, что файл
лежит в `$HOME/inventory-private/` и доступен только владельцу.

```sh
chmod 700 "$HOME/inventory-private"
chmod 600 "$HOME/inventory-private/inventory.sqlite3"
docker compose --env-file .env.vps run --rm --no-deps \
  --user "$(id -u):$(id -g)" \
  --volume "$HOME/inventory-private/inventory.sqlite3:/input/inventory.sqlite3:ro" \
  api python -m app.cli.import_sqlite /input/inventory.sqlite3
```

Импорт обновляет временную копию SQLite до актуальной схемы и печатает
число перенесённых строк. Он завершится с ошибкой, если целевая база
уже содержит данные. После импорта проверьте наличие администратора и
сравните каталог, полки и остатки в веб-панели со старой базой.

## 3. Открыть сайт и проверить вход

```sh
docker compose --env-file .env.vps up -d --wait proxy
curl --fail https://inventory.example.com/api/v1/ready
```

Замените домен в примере на свой. Откройте `https://inventory.example.com/`,
войдите администратором и проверьте «Обзор склада» и «Журнал операций». В журнале
отображаются принятые складские операции и изменения из веб-панели. Для мобильной
операции сохраняются серверное время и, если приложение его передало, время на
телефоне. Фильтр периода использует серверное время.

## 4. Подключить Android-приложение

APK собирается на машине разработчика или в EAS Build. На VPS постоянно
работает только API, которым пользуется приложение.
Файл `.easignore` ограничивает содержимое сборки мобильным проектом.
При сборке из распакованного архива можно принять предложение EAS создать
локальный Git-репозиторий.

1. В каталоге `mobile` выполните `npm ci` и `npm run typecheck`.
2. Войдите в свою учётную запись Expo и привяжите проект к EAS. Если привязки
   ещё нет, выполните `npx eas-cli@latest init` из каталога `mobile`.
3. Укажите адрес VPS в переменной `EXPO_PUBLIC_API_URL` для окружения EAS
   `preview`. Подставьте свой домен. Это публичный адрес, который попадёт
   в сборку. Адрес также можно ввести на экране входа приложения.
4. Соберите APK профилем `preview` и установите одну сборку на тестовые телефоны.
   Профиль использует внутреннее распространение Expo.

```sh
npx eas-cli@latest env:create --environment preview \
  --name EXPO_PUBLIC_API_URL --value https://inventory.example.com --visibility plaintext
npx eas-cli@latest build --platform android --profile preview
```

Первый пилот. Войти на телефоне под работником, разместить товар по штрихкоду
и QR полки, проверить новый остаток и запись под этим логином в веб-панели.
Повторить с временно отключённой сетью, дождаться синхронизации, затем
выполнить корректировку под администратором и проверить остаток до и после
в журнале. QR полки можно получить в поле `qr` ответа
`GET /api/v1/warehouse/snapshot`; он имеет формат `shelf:<id>`.

## Эксплуатация

Перед обновлением и по расписанию сохраняйте резервную копию PostgreSQL.
Храните копию вне VPS и периодически проверяйте восстановление в отдельную базу.

```sh
umask 077
backup="inventory-$(date +%F-%H%M%S).dump"
docker compose --env-file .env.vps exec -T db \
  pg_dump -U inventory -d inventory -Fc > "$backup"
docker compose --env-file .env.vps exec -T db pg_restore --list < "$backup"
```

Для проверки восстановления используйте отдельную базу.

```sh
restore_db="inventory_restore_$(date +%Y%m%d%H%M%S)"
docker compose --env-file .env.vps exec -T db createdb -U inventory "$restore_db"
docker compose --env-file .env.vps exec -T db \
  pg_restore -U inventory -d "$restore_db" --exit-on-error < "$backup"
```

Проверить контейнеры, посмотреть ошибки запуска и обновить образ приложения
можно следующими командами.

```sh
docker compose --env-file .env.vps ps
docker compose --env-file .env.vps logs --tail=100 proxy api db
docker compose --env-file .env.vps up -d --build --wait
```

Обычная остановка стека через `docker compose --env-file .env.vps down`
сохраняет базу. Опция `--volumes` удаляет том вместе с базой.

Документация для установки и сборки. [Docker Engine](https://docs.docker.com/engine/install/) ·
[HTTPS в Caddy](https://caddyserver.com/docs/automatic-https) ·
[APK в EAS Build](https://docs.expo.dev/build-reference/apk/) ·
[Переменные окружения EAS](https://docs.expo.dev/eas/environment-variables/manage/) ·
[Архив сборки EAS](https://docs.expo.dev/build-reference/project-upload/)
