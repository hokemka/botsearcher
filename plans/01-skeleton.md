# Этап 1 — Каркас

**Цель:** бот запускается, юзер регистрируется и заполняет профиль, админ попадает в админку.

## Задачи

- [x] `config.py`: чтение `settings.ini` в dataclass-ы (`BotConfig`, `DatabaseConfig`, `RedisConfig`, `TelethonConfig`, `DeepSeekConfig`, `CryptoBotConfig`)
- [x] `tgbot/database`: async engine + sessionmaker, `Base`, модели `User`, `Profile`, `Category`, `UserCategory`, `Setting`
- [x] Alembic: async `env.py`, первая миграция
- [x] Сид категорий (дерево направлений) миграцией
- [x] Репозитории: `UserRepo`, `CategoryRepo`, `SettingRepo`
- [x] Middlewares: `DbSessionMiddleware`, `UserMiddleware` (регистрация + апдейт username), `BanMiddleware`
- [x] `tgbot/utils/emoji.py`: ID премиум-эмодзи константами + хелпер `tg_emoji(id, fallback)`
- [x] Хендлеры юзера: `/start` (главное меню), `👤 Профиль`, выбор направлений (дерево, галочки), «О себе» (FSM), `/terms`, `/support`
- [x] Хендлеры админа: `/admin`, фильтр `IsAdmin`, главное меню админки (кнопки разделов-заглушек)
- [x] `main.py`: Bot + Dispatcher + RedisStorage, роутеры, команды бота, логирование

## Готово, когда

- `alembic upgrade head` создаёт таблицы и категории
- `/start` создаёт юзера, повторный `/start` не дублирует
- Галочки направлений сохраняются, «О себе» сохраняется и показывается в профиле
- `/admin` открывается только для `admin_ids`
