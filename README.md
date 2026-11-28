# BotSearcher

Бот ищет заказы во фриланс-чатах Telegram через пул юзербот-аккаунтов, отсекает спам и рекламу, подбирает заказы под профиль пользователя и присылает уведомления. Есть ИИ-классификация и отклики (DeepSeek), подписка за Telegram Stars и CryptoBot.

План — [plan.md](plan.md), чек-листы этапов — [plans/](plans/).

## Как устроено

| Сервис | Что делает |
|---|---|
| `bot` (`main.py`) | интерфейс пользователя, админка, оплаты, напоминания о подписке |
| `worker` (`worker.py`) | держит юзербот-аккаунты (Telethon), вступает в чаты, читает сообщения, фильтрует, рассылает заказы |
| `postgres` | данные |
| `redis` | FSM, очередь сообщений, дедуп, команды от бота к воркеру |
| `migrate` | одноразово применяет миграции перед стартом |
| `backup` | `pg_dump` раз в сутки, хранит 7 последних |

Воркер должен быть **один**: одну сессию Telegram нельзя запускать в двух процессах.

## Установка на сервер (Docker)

Нужны Docker и Docker Compose v2.

```bash
git clone https://github.com/hokemka/botsearcher.git
```

```bash
cd botsearcher
```

```bash
cp settings.example.ini settings.ini
```

```bash
cp .env.example .env
```

В `.env` задайте длинный случайный `POSTGRES_PASSWORD`. В `settings.ini` заполните как минимум:

- `[bot] token` — токен от @BotFather;
- `[bot] admin_ids` — ваш Telegram ID (несколько через запятую);
- `[bot] support_username` — контакт поддержки для `/support` и `/paysupport`;
- `[telethon] api_id`, `api_hash` — с my.telegram.org, нужны для входа в аккаунты по номеру;
- `[deepseek] api_key` — если нужен ИИ;
- `[cryptobot] token` и `testnet` — если нужна оплата криптой.

Строки `[database] dsn` и `[redis] url` в Docker не важны: compose подставляет их через переменные окружения `DATABASE_DSN` и `REDIS_URL`.

```bash
docker compose up -d --build
```

Проверить, что всё поднялось:

```bash
docker compose ps
```

```bash
docker compose logs -f bot worker
```

Логи контейнеров ротируются сами: до 5 файлов по 10 МБ на сервис.

## Первый запуск

1. Напишите боту `/start`, затем `/admin`.
2. **Прокси** — добавьте прокси текстом или .txt файлом, бот их проверит.
3. **Аккаунты** — загрузите `.session` + `.json` (можно .zip) или войдите по номеру.
4. **Чаты** — добавьте ссылки на чаты или папки `t.me/addlist/...`. Аккаунты начнут вступать по очереди.
5. **ИИ** и **Тарифы и оплаты** — по желанию.

Премиум-эмодзи в сообщениях и на кнопках отображаются, только если у владельца бота есть Telegram Premium.

## Обновление

```bash
git pull
```

```bash
docker compose up -d --build
```

Миграции применятся автоматически сервисом `migrate`. Сессии аккаунтов лежат в томе `sessions` и переживают пересборку.

## Бэкапы

Дампы пишутся в `./backups` раз в сутки, хранятся 7 последних. Сделать дамп прямо сейчас:

```bash
docker compose exec postgres pg_dump -U botsearcher -d botsearcher --no-owner | gzip > backups/manual_$(date +%F).sql.gz
```

Восстановление (остановите бот и воркер, затем залейте дамп в пустую базу):

```bash
docker compose stop bot worker
```

```bash
docker compose exec postgres sh -c 'dropdb -U botsearcher botsearcher && createdb -U botsearcher botsearcher'
```

```bash
gunzip -c backups/botsearcher_YYYY-MM-DD_HH-MM.sql.gz | docker compose exec -T postgres psql -U botsearcher -d botsearcher
```

```bash
docker compose up -d
```

Файлы сессий бэкапятся отдельно — это том `sessions`:

```bash
docker run --rm -v botsearcher_sessions:/sessions -v "$PWD/backups:/backup" alpine tar czf /backup/sessions_$(date +%F).tar.gz -C /sessions .
```

## Локальный запуск без Docker

Нужны Python 3.12+, PostgreSQL 16+, Redis 7+.

```bash
python -m venv .venv
```

```bash
.venv/bin/pip install -r requirements-dev.txt
```

```bash
cp settings.example.ini settings.ini
```

```bash
.venv/bin/alembic upgrade head
```

```bash
.venv/bin/python main.py
```

```bash
.venv/bin/python worker.py
```

Тесты:

```bash
.venv/bin/python -m pytest
```
