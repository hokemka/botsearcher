# Этап 7 — Деплой

**Цель:** проект поднимается одной командой на любом VPS.

## Задачи

- [ ] `Dockerfile` (python:3.12-slim, без root)
- [ ] `docker-compose.yml`: `postgres`, `redis`, `migrate` (одноразовый `alembic upgrade head`), `bot`, `worker`; volumes для БД, Redis и `sessions/`
- [ ] Бэкап Postgres: сервис с `pg_dump` раз в сутки, хранить 7 последних
- [ ] Ротация логов
- [ ] `README.md`: установка, настройка `settings.ini`, запуск, обновление, бэкап/восстановление

## Готово, когда

- `docker compose up -d` на чистой машине поднимает всё
- После `docker compose restart` сессии аккаунтов живы
