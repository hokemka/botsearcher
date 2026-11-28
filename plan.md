# BotSearcher — план

Бот ищет заказы во фриланс-чатах Telegram через пул юзербот-аккаунтов (Telethon), отсекает спам и рекламу, матчит заказ с профилем пользователя и присылает уведомление. Дальше: подписка (Stars + CryptoBot) и ИИ-ответы (DeepSeek).

---

## 0. Что решили

| Вопрос | Решение |
|---|---|
| Тестовый бот | @reshala_help_bot. Токен только в `settings.ini`, в git не попадает |
| БД | **PostgreSQL** (asyncpg) + **Redis** |
| Прокси | любой формат: строкой, списком, файлом; SOCKS4/5, HTTP, MTProto |
| Оплата | Telegram Stars + CryptoBot (Crypto Pay API) |
| ИИ | DeepSeek API напрямую |
| Режим бота | long polling (вебхук не нужен, CryptoBot проверяем поллингом) |

**Почему Postgres, а не SQLite.** В проекте два процесса (бот и воркер), которые пишут в БД одновременно. SQLite на конкурентной записи ловит `database is locked`. asyncpg — самый быстрый async-драйвер под Python. Redis держит то, что должно быть мгновенным: дедуп, очередь сообщений, FSM, кэш.

---

## 1. Как это работает

```
Аккаунты (Telethon) ── слушают чаты
        │
        ▼  Redis Stream "raw_messages"
 Обработчик
        ├─ дедуп: msg (chat_id+msg_id) и текст (хеш нормализованного текста, 24ч)
        ├─ стоп-фильтр: минус-слова, длина, "ищу работу", "возьму заказ", реклама
        ├─ триггеры: нужен, ищу, требуется, сделать, ТЗ, бюджет, оплата...
        ├─ ИИ (если включён): заказ/спам, категории, бюджет, кратко
        ▼
 Матчинг с профилями (категории + ключевики + минус-слова юзера)
        ▼
 Уведомление пользователю (с учётом тарифа: мгновенно / с задержкой)
```

Без ИИ бот работает на ключевиках. ИИ — надстройка, а не обязательная часть.

---

## 2. Стек (версии проверены на PyPI, 28.11.2026)

| Что | Чем |
|---|---|
| Python | 3.12+ |
| Бот | aiogram **3.34.0** (Bot API 10.5) |
| Юзерботы | Telethon **1.46.0** + `cryptg` (ускоряет шифрование) |
| Прокси | python-socks[asyncio] **3.2.2** |
| БД | PostgreSQL 16+, SQLAlchemy **2.1.9** async, asyncpg **0.32.0**, Alembic |
| Кэш/очередь/FSM | Redis 7+, `redis` (asyncio) |
| ИИ | `openai` **3.60.0** (DeepSeek OpenAI-совместимый) |
| CryptoBot | свой тонкий клиент на aiohttp (`aiocryptopay` не обновлялся с 07.2025) |
| Планировщик | APScheduler |
| Деплой | Docker Compose: `bot`, `worker`, `postgres`, `redis` |

Два процесса: **bot** (aiogram) и **worker** (пул Telethon). Связь через Redis (Streams для сообщений, pub/sub для команд вида «подключи аккаунт» или «вступи в чат»).

---

## 3. Структура проекта

```
botsearcher/
├── settings.ini              # секреты, в .gitignore
├── settings.example.ini      # шаблон, в git
├── main.py                   # бот
├── worker.py                 # пул аккаунтов + обработчик сообщений
├── config.py
├── docker-compose.yml
├── requirements.txt
├── sessions/                 # .session файлы, в .gitignore
├── tgbot/
│   ├── handlers/
│   │   ├── user/             # start, profile, orders, subscription, support
│   │   └── admin/            # panel, accounts, proxies, chats, broadcast, users, stats, filters, ai, tariffs
│   ├── fsm/
│   ├── keyboards/
│   ├── middlewares/          # db, ban, subscription, throttling
│   ├── services/             # users, orders, matching, ai, payments_stars, cryptopay, broadcast, export
│   ├── database/             # models, repositories, migrations
│   └── utils/                # emoji.py (ID премиум-эмодзи), proxy_parser.py, text.py
└── userbot/
    ├── pool.py               # запуск/стоп аккаунтов
    ├── auth.py               # вход по номеру, импорт .session/.json
    ├── listener.py           # приём сообщений → Redis
    ├── processor.py          # дедуп, фильтры, ИИ, матчинг, рассылка уведомлений
    ├── chats.py              # вступление в чаты, папки, распределение
    ├── health.py             # проверки, статусы, события вылета
    └── proxy_check.py        # проверка прокси
```

---

## 4. Прокси (любой формат)

**Принимаемые форматы:** одна строка, много строк в сообщении или `.txt` файл.

| Формат | Пример |
|---|---|
| схема + авторизация | `socks5://user:pass@1.2.3.4:1080` |
| схема без авторизации | `http://1.2.3.4:8080` |
| user:pass@host:port | `user:pass@1.2.3.4:1080` |
| host:port@user:pass | `1.2.3.4:1080@user:pass` |
| host:port:user:pass | `1.2.3.4:1080:user:pass` |
| user:pass:host:port | `user:pass:1.2.3.4:1080` |
| host:port | `1.2.3.4:1080` |
| через пробел/таб | `1.2.3.4 1080 user pass` |
| MTProto ссылка | `tg://proxy?server=..&port=..&secret=..`, `https://t.me/proxy?server=...` |

Схемы: `socks5`, `socks5h`, `socks4`, `http`, `https`. Если схемы нет, тип определяется при проверке (сначала SOCKS5, потом HTTP), а дефолт задаётся в настройках.

4 части через `:` различаем так: если 2-я часть — число (порт), а 1-я похожа на IP/домен, это `host:port:user:pass`. Если 4-я — число, а 3-я похожа на хост, это `user:pass:host:port`.

**Проверка:** коннект через прокси к DC Telegram (`149.154.167.51:443`), таймаут 10с, пинг в мс, внешний IP. Отчёт: *«Добавлено 47, битых 3, дубли 2»*.

**Привязка:** 1 прокси на 1 аккаунт (максимум 2–3). Если прокси умер, аккаунту автоматически выдаётся свободный из пула, а админу уходит алерт.

---

## 5. Аккаунты (Telethon)

**Добавление:**
- **`.session` + `.json`** (формат продавцов: `app_id`, `app_hash`, `device`, `sdk`, `app_version`, `lang_pack`, `system_lang_pack`, `twoFA`). Параметры устройства из json обязательно передаём в `TelegramClient`, иначе Telegram видит смену девайса и банит. Можно закинуть zip с пачкой.
- **Вручную через бота:** номер → код → 2FA. Код просим вводить через дефисы `1-2-3-4-5`: если Telegram увидит, что код переслали в сообщении, вход заблокируют.
- Опционально `tdata` через `opentele`.

**Статусы и ошибки Telethon:**

| Статус | Ошибки |
|---|---|
| 🟢 работает | — |
| 🟡 флудвейт до HH:MM | `FloodWaitError` (`.seconds`) |
| 🔴 бан | `UserDeactivatedBanError`, `UserDeactivatedError`, `PhoneNumberBannedError` |
| ⚫ сессия слетела | `AuthKeyUnregisteredError`, `SessionRevokedError`, `SessionExpiredError` |
| ⚫ сессия в двух местах | `AuthKeyDuplicatedError` (одну сессию нельзя запускать в двух процессах) |
| 🧊 заморожен | `FrozenMethodInvalidError` (Telegram замораживает спам-аккаунты, они становятся read-only) |
| ⚪ прокси | `ConnectionError`, ошибки python-socks |
| ⏸ выключен | вручную |

**Мониторинг:**
- Health-check каждые 5 мин (`get_me()`), автопереподключение.
- Каждая смена статуса пишется в `account_events`: время, старый и новый статус, ошибка.
- Алерт админу: *«Аккаунт +7999***12 вылетел в 14:32 — сессия завершена с другого устройства. Проработал 3д 4ч, нашёл 128 заказов»*.
- Когда аккаунт вылетает, его чаты раздаются живым аккаунтам.
- По каждому аккаунту видно: чаты, прочитано сообщений, найдено заказов, аптайм, история вылетов, прокси.

Аккаунты только читают, поэтому риск бана минимальный. Опаснее всего массовое вступление в чаты.

---

## 6. Чаты и папки

- Добавление: `@username`, `t.me/name`, `t.me/+hash`, папка `t.me/addlist/slug`, списком или файлом.
- **Папка:** `CheckChatlistInviteRequest(slug)` → `ChatlistInvite` (title, peers, chats) или `ChatlistInviteAlready` (filter_id, missing_peers, already_peers). Дальше `JoinChatlistInviteRequest(slug, peers)`, где `peers` можно передать подмножеством. Так одна папка раскидывается по разным аккаунтам.
- Лимит: 500 каналов/супергрупп на аккаунт (`ChannelsTooMuchError`). Держим ≤ 400.
- Вступление идёт очередью: рандомная пауза 60–180с, ≤ 20–30 вступлений в сутки на аккаунт.
- Ошибки вступления: `InviteRequestSentError` (заявка отправлена, ждём), `InviteHashExpiredError`, `ChannelPrivateError`, `UserAlreadyParticipantError`.
- Статистика по чату: заказов, % спама, последняя активность. «Мёртвые» чаты бот предлагает удалить.

---

## 7. Профиль пользователя

- **Направления** (мультивыбор галочками, дерево правит админ):
  - Разработка → Веб · Боты · Скрипты/парсеры · Мини-аппы · Мобилки · Десктоп
  - Дизайн → UI/UX · Логотипы · Баннеры
  - Тексты · Видеомонтаж · SMM/таргет
- **О себе:** свободный текст (стек, опыт, цены, что не берёшь). ИИ использует его для матчинга и генерации ответа.
- Свои ключевые слова и минус-слова.
- Вкл/выкл уведомлений, тихие часы.

---

## 8. Уведомление о заказе

```
🆕 Новый заказ · Боты

Нужен бот для записи клиентов в барбершоп, оплата через ЮKassa...

💰 Бюджет: 15 000 ₽
💬 Чат: Фриланс | Заказы IT
👤 Контакт: @client_name

[ Перейти к сообщению ]
[ Сгенерировать ответ ]   ← только если ИИ включён и тариф позволяет
[ Не релевантно ]          ← фидбек
```

- Ссылка на сообщение: публичный чат → `https://t.me/{username}/{msg_id}`, приватный → `https://t.me/c/{channel_id}/{msg_id}` (channel_id без `-100`).
- Контакт: `@username` автора. Если юзернейма нет — пометка «профиль скрыт» и ссылка на сообщение. Плюс всё, что regex вытащил из текста: `@юзернеймы`, `t.me/...`, телефоны, email, `wa.me`.
- Сгенерированный ответ приходит с кнопками `Скопировать` (`copy_text`) и `Перегенерировать`.

---

## 9. ИИ (DeepSeek)

- **Классификация** делается один раз на заказ, а не на каждого юзера. Ответ в JSON.
- В ИИ попадает только то, что прошло ключевики. Результат кэшируется по хешу текста.
- **Генерация ответа:** по кнопке, промпт = заказ + направления + «о себе». Лимит генераций в день по тарифу.
- **Цена:** классификация ≈ $0.0001 за сообщение на `deepseek-flash`, то есть 10 000 сообщений ≈ $1.
- В админке: вкл/выкл, модель (список подтягивается через `GET /models`), промпты, расход токенов, баланс.
- Если баланс кончился (402), бот сам переключается на ключевики и шлёт алерт админу.

---

## 10. Админка

| Раздел | Что внутри |
|---|---|
| 📊 Статистика | юзеры (всего/новые/активные), подписки, выручка Stars/крипта, заказы (сырые → после фильтра → после ИИ), расход ИИ, живые/мёртвые акки, топ чатов |
| 🤖 Аккаунты | список со статусами, добавить (.session / zip / вручную), прокси, вкл/выкл, удалить, лог событий, история вылетов, статистика |
| 🌐 Прокси | добавить (любой формат, пачкой), проверить все, пинг/IP, кто к какому акку привязан, удалить битые |
| 💬 Чаты | список, добавить чат/папку, какой акк слушает, статистика, удалить мёртвые |
| 📣 Рассылка | любое сообщение с форматированием и медиа → URL-кнопки → превью → разослать → статистика |
| 👥 Пользователи | поиск по ID/@username, карточка, изменить баланс, бан/разбан, экспорт в txt |
| 🏷 Категории | дерево направлений |
| 🔤 Фильтры | глобальные триггеры и минус-слова |
| 🧠 ИИ | вкл/выкл, модель, промпты, расход |
| 💳 Тарифы | цены в Stars и в ₽/$, сроки, промокоды, выдать подписку, возврат Stars, вкл/выкл CryptoBot |

---

## 11. Подписка

| | Free | Pro |
|---|---|---|
| Заказы | с задержкой 15 мин, до N в день | мгновенно, без лимита |
| ИИ-ответы | нет | N в день |
| Направления | 1 | все |

- Триал 3 дня Pro.
- **Stars:** месячная автоподписка (`subscription_period`) + разовые тарифы (неделя, 3 месяца).
- **CryptoBot:** разовая оплата тарифа в USDT/TON/BTC, цена в ₽ или $.
- Обязательно для Stars: команды `/terms`, `/support`, `/paysupport`.

---

## 12. Таблицы БД

| Таблица | Ключевые поля |
|---|---|
| `users` | tg_id, username, first_name, created_at, is_banned, balance, trial_used |
| `profiles` | user_id, about, keywords[], minus_words[], notify, quiet_from/to |
| `categories` | id, parent_id, slug, title, sort |
| `user_categories` | user_id, category_id |
| `tariffs` | id, title, days, price_stars, price_fiat, fiat, is_recurring, ai_limit |
| `subscriptions` | user_id, tariff_id, expires_at, source (stars/crypto/admin/trial), stars_charge_id, is_canceled |
| `payments` | user_id, provider, external_id (unique: charge_id / invoice_id), amount, currency, status, payload, created_at |
| `proxies` | type, host, port, username, password, secret, status, ping_ms, exit_ip, last_check, fails |
| `accounts` | phone, tg_id, session_file, api_id, api_hash, device_json, proxy_id, status, status_until, started_at, msgs_read, orders_found |
| `account_events` | account_id, at, old_status, new_status, error, details |
| `chats` | tg_id, username, title, invite_link, status, orders_count, spam_count, last_message_at |
| `account_chats` | account_id, chat_id, joined_at, status |
| `orders` | chat_id, msg_id, author_id, author_username, text, text_hash, contacts[], ai_is_order, ai_categories[], ai_budget, ai_summary, created_at |
| `deliveries` | order_id, user_id, sent_at, feedback |
| `ai_usage` | at, kind (classify/reply), user_id, prompt_tokens, cache_hit_tokens, completion_tokens, cost_usd |
| `settings` | key, value (флаги админки: ai_enabled, cryptobot_enabled, триггеры...) |

---

## 13. Этапы

Подробные чек-листы лежат в `plans/`. После каждого этапа идёт коммит и пуш.

| # | Этап | Статус | Файл |
|---|---|---|---|
| 1 | Каркас: бот, БД, профиль, базовая админка | готово | [plans/01-skeleton.md](plans/01-skeleton.md) |
| 2 | Прокси и аккаунты | код готов, ждёт проверки на живых аккаунтах | [plans/02-proxies-accounts.md](plans/02-proxies-accounts.md) |
| 3 | Чаты и поиск заказов | код готов, ждёт проверки на живых аккаунтах | [plans/03-chats-search.md](plans/03-chats-search.md) |
| 4 | Админка полностью | готово | [plans/04-admin.md](plans/04-admin.md) |
| 5 | ИИ (DeepSeek) | код готов, ждёт реального ключа | [plans/05-ai.md](plans/05-ai.md) |
| 6 | Монетизация (Stars + CryptoBot) | код готов, ждёт тестовой среды Stars и тестнета CryptoBot | [plans/06-payments.md](plans/06-payments.md) |
| 7 | Деплой | не начат | [plans/07-deploy.md](plans/07-deploy.md) |

---
---

# ИНСТРУКЦИЯ ДЛЯ ИИ-РАЗРАБОТЧИКА

Всё ниже собрано из официальных доков и исходников библиотек 28.11.2026. Повторно искать не нужно, кроме мест с пометкой «проверить».

## A. Правила кода (от владельца, обязательно)

- Python, aiogram 3.x, async/await везде, type hints.
- **Без комментариев в коде.** Имена должны объяснять сами себя: `get_user_balance`, `cmd_start`, `process_name_input`, `callback_confirm_order`, FSM-классы `RegisterUser`, `AddAccount`, `AddProxy`.
- handlers ≠ логика ≠ клавиатуры. Бизнес-логика в `services/`, запросы к БД в `database/repositories`.
- Секреты только в `settings.ini`, никогда не хардкодить. `settings.ini` и `sessions/` лежат в `.gitignore`.
- Логирование через `logging`, а не `print`. `try/except` с нормальными логами.
- Тексты бота в HTML parse_mode.
- **Только премиум-эмодзи.** В тексте: `<tg-emoji emoji-id="5870982283724328568">⚙️</tg-emoji>`. На кнопках (Inline и Reply): `icon_custom_emoji_id="..."`, без обычных эмодзи в `text`. Кнопка «Назад» с текстом `◁ Назад`. ID берутся из настроек владельца, их надо вынести в `tgbot/utils/emoji.py` как константы (`EMOJI_SETTINGS`, `EMOJI_PROFILE`...).
- Кнопки можно красить: `style="success" | "danger" | "primary"` (Bot API 10.x, есть в aiogram 3.34).
- ⚠️ `icon_custom_emoji_id` и `tg-emoji` в сообщениях бота работают, **только если у владельца бота есть Telegram Premium** (или бот купил юзернейм на Fragment). Без этого эмодзи покажутся обычными. Предупредить владельца при первом запуске.
- Формат ответа владельцу: код по файлам с путями, пояснения только вне кода.

## B. Рассылка и управление юзерами (ТЗ владельца)

**Рассылка:** админ жмёт `📣 Рассылка` → шлёт любое сообщение (форматирование, фото, видео, файлы, альбомы) → бот спрашивает «Добавить кнопки?» [Добавить кнопку] [Нет, продолжить] → название кнопки → ссылка → снова меню (кнопок может быть много) → «Продолжить» → бот показывает финальное превью с медиа и кнопками → [Разослать] [Отмена] → быстрая рассылка → статистика (доставлено / заблокировали / ошибки).
Реализация: хранить `chat_id` + `message_id` исходника, слать через `copy_message` с `reply_markup` (форматирование и медиа сохраняются). Альбомы — `copy_messages`. Скорость ~25 msg/s с семафором, `TelegramRetryAfter` → sleep, `TelegramForbiddenError` → пометить юзера как заблокировавшего.

**Пользователи:** `👥 Пользователи` → [Поиск] [Экспорт]. Экспорт: txt со всеми юзерами (ID, @username, дата регистрации, кол-во заказов, баланс, подписка). Поиск по ID или @username → карточка с теми же полями → [Изменить баланс] [Забанить]/[Разблокировать] в зависимости от статуса.

## C. Telegram Stars (Bot API 10.5, aiogram 3.34)

```python
await bot.send_invoice(
    chat_id=user_id,
    title="Pro на 7 дней",
    description="...",
    payload=f"tariff:{tariff_id}:{user_id}",
    currency="XTR",
    prices=[LabeledPrice(label="Pro", amount=150)],
)

link = await bot.create_invoice_link(
    title="Pro — месяц",
    description="...",
    payload=f"sub:{tariff_id}:{user_id}",
    currency="XTR",
    prices=[LabeledPrice(label="Pro", amount=500)],
    subscription_period=2592000,
)
```

- `currency="XTR"`, `provider_token` не передавать (или `""`).
- `prices` — **ровно один** `LabeledPrice`, `amount` в звёздах (целое).
- `payload` 1–128 байт, юзеру не показывается.
- `subscription_period` есть только в `createInvoiceLink`, всегда **2592000** (30 дней), цена ≤ **10000** Stars. Продление автоматическое, каждое продление присылает новый `successful_payment`.
- `pre_checkout_query` → `answer_pre_checkout_query(pre_checkout_query_id, ok=True)` **в течение 10 секунд**, иначе платёж отменится. При `ok=False` обязателен `error_message`. Проверять тут только payload, тариф и бан, без тяжёлой логики.
- Выдавать подписку **только** по `message.successful_payment`, ответа на pre_checkout для этого недостаточно.
- `SuccessfulPayment`: `currency`, `total_amount`, `invoice_payload`, `telegram_payment_charge_id`, `provider_payment_charge_id`, `subscription_expiration_date` (unix, только для подписок), `is_recurring`, `is_first_recurring`.
- Идемпотентность: `payments.external_id = telegram_payment_charge_id` (unique). Для автоподписки `expires_at = subscription_expiration_date`.
- Возврат: `bot.refund_star_payment(user_id, telegram_payment_charge_id)`.
- Отмена/возобновление автопродления: `bot.edit_user_star_subscription(user_id, telegram_payment_charge_id, is_canceled=True|False)`.
- Для админки: `bot.get_star_transactions(offset, limit≤100)` → `StarTransaction(id, amount, nanostar_amount, date, source, receiver)`, `bot.get_my_star_balance()` → `StarAmount(amount, nanostar_amount)`.
- Обязательно по правилам: `/terms` (юзер подтверждает, что согласен, до покупки), `/support`, `/paysupport` (обработка споров и возвратов).
- Тесты: тестовая среда Telegram (отдельный бот в тестовом @BotFather). В aiogram `TelegramAPIServer` есть тестовый эндпоинт `https://api.telegram.org/bot{token}/test/{method}`.

## D. CryptoBot (Crypto Pay API)

- Токен: @CryptoBot → Crypto Pay → Create App. Тестнет: @CryptoTestnetBot.
- Base: `https://pay.crypt.bot/api/{method}`, тестнет `https://testnet-pay.crypt.bot/api/{method}`.
- Заголовок: `Crypto-Pay-API-Token: <token>`. GET с query или POST с JSON.
- Ответ: `{"ok": true, "result": ...}` / `{"ok": false, "error": {"code": int, "name": str}}`.
- **createInvoice:**
  - `currency_type`: `crypto` (по умолчанию) | `fiat`
  - `asset` (для crypto): USDT, TON, BTC, ETH, LTC, BNB, TRX, USDC
  - `fiat` (для fiat): RUB, USD, EUR, BYN, UAH, KZT, UZS, GEL, TRY, AMD, THB, INR, BRL, IDR, AZN, AED, PLN, ILS, KGS, TJS
  - `accepted_assets`: через запятую, для fiat-инвойсов
  - `amount`: строка/число, `"125.50"`
  - `description` ≤ 1024, `hidden_message` ≤ 2048 (показывается после оплаты)
  - `paid_btn_name`: `viewItem` | `openChannel` | `openBot` | `callback` + `paid_btn_url` (обязателен вместе с ним)
  - `payload` ≤ 4 KB (сюда `user_id:tariff_id`)
  - `allow_comments`, `allow_anonymous` (по умолчанию true)
  - `expires_in`: 1–2678400 сек
  - `swap_to`: автообмен после оплаты
- **Invoice:** `invoice_id`, `hash`, `status` (`active` | `paid` | `expired`), `amount`, `asset`/`fiat`, `currency_type`, `bot_invoice_url` (ссылка на оплату в @CryptoBot), `mini_app_invoice_url`, `web_app_invoice_url`, `created_at`, `paid_at`, `paid_asset`, `paid_amount`, `paid_usd_rate`, `fee_amount`, `payload`.
- `getInvoices`: `invoice_ids` (через запятую), `status`, `asset`, `offset`, `count` 1–1000. Ответ: `result.items`.
- `deleteInvoice(invoice_id)`, `getMe`, `getBalance`, `getExchangeRates`, `getCurrencies`, `getStats`.
- **Подтверждение оплаты в MVP — поллингом:** кнопка «Проверить оплату» + фоновая задача раз в 30–60с вызывает `getInvoices(invoice_ids=..., status="paid")` по активным инвойсам из БД. Идемпотентность по `payments.external_id = invoice_id`.
- **Вебхук (на будущее):** включается в настройках приложения в @CryptoBot, нужен HTTPS. Тело: `{update_id, update_type: "invoice_paid", request_date, payload: Invoice}`. Подпись: заголовок `crypto-pay-api-signature` = `hex(HMAC_SHA256(key=sha256(token).digest(), msg=raw_body))`. Сравнивать через `hmac.compare_digest`. Вебхуки могут прийти повторно, обработка должна быть идемпотентной. Путь URL делать секретным.
- Проверить: официальная дока переехала на `help.send.tg/en/articles/10279948-crypto-pay-api` (за Cloudflare, из контейнера не открылась). Поля выше взяты из исходников `aiocryptopay` 0.4.8. При реализации сверить `bot_invoice_url` с живым ответом `createInvoice` в тестнете.
- ⚠️ **Правила Telegram:** цифровые товары в ботах должны продаваться **только за Stars** (FAQ payments-stars: *«Can I accept payment in cryptocurrency instead of Telegram Stars? No.»*). Владелец решил оставить CryptoBot осознанно. Поэтому CryptoBot делаем **отключаемым флагом** `cryptobot_enabled` в админке, чтобы при претензиях Telegram выключить его одной кнопкой.

## E. DeepSeek API

```python
client = AsyncOpenAI(api_key=cfg.deepseek_key, base_url="https://api.deepseek.com", timeout=30, max_retries=2)

response = await client.chat.completions.create(
    model="deepseek-flash",
    messages=[{"role": "system", "content": CLASSIFY_PROMPT}, {"role": "user", "content": text}],
    response_format={"type": "json_object"},
    max_tokens=400,
    temperature=0,
    extra_body={"thinking": {"type": "disabled"}},
    user=str(internal_user_id),
)
```

- Модели: **`deepseek-flash`** (DeepSeek-V4.1-Flash-1017, контекст 1M, concurrency 2500) и `deepseek-v4-pro` (V4-Pro-0813, concurrency 500). Старые `deepseek-chat`/`deepseek-reasoner` выключены 24.07.2026. Для нас `deepseek-flash` везде. Модель хранить в настройках, а не в коде.
- **Thinking включён по умолчанию**, его нужно выключать: `extra_body={"thinking": {"type": "disabled"}}`. В thinking-режиме `temperature` игнорируется.
- **Цены за 1M токенов (flash):** вход cache hit $0.003 / miss $0.15 / выход $0.60 вне пика. Пик (будни 01:00–04:00 и 06:00–10:00 UTC) стоит вдвое дороже. Pro: $0.022 / $0.66 / $1.98 вне пика.
- **JSON mode:** `response_format={"type": "json_object"}`. В промпте обязательно слово `json` и пример JSON. Ставить `max_tokens`. **Ответ может прийти из одних пробелов** (если модель выдала не-JSON): проверять `content.strip()` и делать 1 ретрай.
- **Кэш контекста автоматический по префиксу.** System-промпт держать неизменным и первым (список категорий тоже в нём, в стабильном порядке), текст заказа ставить последним. В `usage` смотреть `prompt_cache_hit_tokens` / `prompt_cache_miss_tokens` и писать в `ai_usage`.
- `user` / `user_id`: ASCII ≤ 512 байт, без персональных данных (только внутренний id).
- Ошибки: 400 формат, 401 ключ, **402 баланс кончился** (→ выключить ИИ + алерт админу), 422 параметры, **429** лимит (бэкофф), 500/503 (ретрай с паузой).
- Доступные модели: `await client.models.list()`.

**Классификация, формат ответа:**
```json
{"is_order": true, "is_spam": false, "categories": ["bots", "web"], "budget": "15000 RUB", "summary": "Бот записи в барбершоп с оплатой", "contact": "@client", "confidence": 0.92}
```
Признаки НЕ заказа: исполнитель предлагает услуги («сделаю», «портфолио», «#помогу», «ищу заказы»), реклама каналов/курсов/заработка, вакансии в офис (настраивается), крипто-скам.

**Генерация ответа:** без thinking, обычный текст. 3–6 предложений, по-человечески, без «Здравствуйте, уважаемый», с упоминанием релевантного опыта из «о себе», с одним уточняющим вопросом. Цену называть, только если она указана в «о себе».

## F. Telethon

```python
client = TelegramClient(
    session=str(session_path),
    api_id=account.api_id,
    api_hash=account.api_hash,
    device_model=device["device"],
    system_version=device["sdk"],
    app_version=device["app_version"],
    lang_code=device["lang_pack"],
    system_lang_code=device["system_lang_pack"],
    proxy={"proxy_type": "socks5", "addr": host, "port": port, "username": user, "password": pwd, "rdns": True},
)
```

- `proxy`: dict с ключами `proxy_type` (`socks5` | `socks4` | `http`), `addr`, `port`, `username`, `password`, `rdns`. Нужен `python-socks[asyncio]`, без него прокси **молча игнорируется** (только warning).
- MTProto: `connection=ConnectionTcpMTProxyRandomizedIntermediate`, `proxy=(host, port, secret)`.
- Смена прокси на лету: `client.set_proxy(...)`, применяется при реконнекте.
- Вход: `send_code_request(phone)` → `sign_in(phone, code, phone_code_hash=...)` → при `SessionPasswordNeededError` → `sign_in(password=...)`. Ошибки: `PhoneCodeInvalidError`, `PhoneCodeExpiredError`, `PasswordHashInvalidError`, `PhoneNumberInvalidError`, `PhoneNumberBannedError`.
- Папки: `functions.chatlists.CheckChatlistInviteRequest(slug=...)`, `functions.chatlists.JoinChatlistInviteRequest(slug=..., peers=[...])`.
- Telethon v1 в режиме поддержки, но стабилен и обновляется (1.46.0 от 17.11.2026). Берём его.
- Один `.session` = один процесс. Иначе `AuthKeyDuplicatedError` и сессия умирает.
- Слушать через один глобальный `events.NewMessage()`, фильтровать по in-memory set chat_id (обновляется через Redis pub/sub). Не пересоздавать хендлеры на каждый чат.

## G. Дедуп и фильтры

- `SET msg:{chat_id}:{msg_id} 1 NX EX 172800`: несколько аккаунтов в одном чате дают одно сообщение.
- Нормализация текста (lower, без эмодзи, пунктуации и лишних пробелов) → sha1 → `SET txt:{hash} NX EX 86400`. Один пост в 10 чатах = 1 заказ.
- Длина 30–3000 символов.
- Триггеры и минус-слова хранить в `settings`, редактировать из админки, компилировать в regex при изменении.

## H. Порядок работы и критерии готовности

1. Каркас запускается `python main.py`, миграции `alembic upgrade head`. /start регистрирует юзера, профиль сохраняется, админка открывается только для `admin_ids`.
2. Прокси: 9 форматов из раздела 4 парсятся (unit-тесты на парсер). Аккаунт с .session+.json подключается через прокси, статус меняется при `get_me()`, алерт приходит.
3. Сообщение из тестового чата доходит до юзера с подходящей категорией ≤ 5 сек. Дубль не приходит.
4. Рассылка с фото и 2 кнопками доходит, статистика верная. Экспорт txt открывается.
5. ИИ: спам-пост «Сделаю бота недорого, портфолио в профиле» отсекается, заказ «Нужен парсер Авито, бюджет 5к» проходит с категорией. Расход пишется.
6. Stars в тестовой среде: оплата → подписка активна, повторный `successful_payment` не дублирует. CryptoBot в тестнете: инвойс → оплата → поллинг активирует подписку.
7. `docker compose up -d` поднимает всё, бэкап Postgres по крону.
