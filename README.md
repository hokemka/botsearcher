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

```bash
.venv/bin/alembic upgrade head
```

```bash
.venv/bin/python main.py
```
