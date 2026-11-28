# BotSearcher

Бот ищет заказы во фриланс-чатах Telegram и присылает подходящие пользователям. План — [plan.md](plan.md), этапы — [plans/](plans/).

## Запуск локально

Нужны Python 3.12+, PostgreSQL 16+, Redis 7+.

```bash
python -m venv .venv
```

```bash
.venv/bin/pip install -r requirements.txt
```

```bash
cp settings.example.ini settings.ini
```

Заполнить в `settings.ini` минимум: `[bot] token`, `admin_ids`, `[database] dsn`.
Для входа в аккаунты по номеру нужны ещё `[telethon] api_id` и `api_hash` с my.telegram.org.

```bash
.venv/bin/alembic upgrade head
```

Бот и воркер — два отдельных процесса, запускать оба:

```bash
.venv/bin/python main.py
```

```bash
.venv/bin/python worker.py
```

Бот — интерфейс и админка. Воркер держит юзербот-аккаунты (Telethon), раз в 5 минут проверяет их и шлёт админам алерты о вылетах. Команды от бота воркер получает через Redis.

## Аккаунты и прокси

- Прокси добавляются в админке `Прокси` текстом или .txt файлом в любом формате, сразу проверяются.
- Аккаунты добавляются в админке `Аккаунты`: файлами `.session` + `.json` (можно .zip, сессии Pyrogram конвертируются сами) или входом по номеру.
- Каждому аккаунту выдаётся свой живой прокси. Сколько аккаунтов можно вешать на один прокси и можно ли подключаться без прокси — настраивается там же.
- Файлы сессий лежат в `sessions/` (в git не попадают). Одну сессию нельзя запускать в двух местах одновременно — Telegram её сбросит.

## Тесты

```bash
.venv/bin/pip install -r requirements-dev.txt
```

```bash
.venv/bin/python -m pytest
```
