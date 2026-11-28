# Этап 7 — Деплой

**Цель:** проект поднимается одной командой на любом VPS.

## Задачи

- [x] `Dockerfile` (python:3.12-slim, пользователь `app` без root, `.dockerignore` без секретов и сессий)
- [x] `docker-compose.yml`: `postgres`, `redis` (AOF), `migrate` (одноразовый `alembic upgrade head`), `bot`, `worker`; volumes для БД, Redis и `sessions/`; healthchecks и порядок старта
- [x] Бэкап Postgres: сервис `backup` с `pg_dump` раз в сутки, хранит 7 последних (`deploy/backup.sh`)
- [x] Ротация логов: json-file драйвер, 5 × 10 МБ на сервис
- [x] `README.md`: установка, настройка `settings.ini` и `.env`, запуск, обновление, бэкап/восстановление БД и сессий
- [x] `DATABASE_DSN` / `REDIS_URL` из окружения переопределяют `settings.ini` (compose подставляет их сам)

## Что проверено

Образ собран и стек поднят через `docker compose up` в песочнице: миграции 0001–0005 применились, воркер стартовал и пишет heartbeat, бэкап создал дамп после миграций, сообщение в Redis Stream превратилось в заказ в Postgres внутри контейнеров, файл в томе `sessions` пережил `docker compose restart`. Бот в песочнице падал только из-за отсутствия доступа к `api.telegram.org`.

По ходу найдено и исправлено: redis-py 8 по умолчанию рвёт блокирующие чтения через 5 с (`socket_timeout=5`) — стрим и pub/sub воркера падали; теперь клиент создаётся через `tgbot/utils/redis.py` без таймаута чтения, с keepalive и health-check.

## Готово, когда

- `docker compose up -d` на чистой машине поднимает всё ✅
- После `docker compose restart` сессии аккаунтов живы ✅
