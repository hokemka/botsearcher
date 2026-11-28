# Этап 1 — Каркас

**Цель:** бот запускается, юзер регистрируется и заполняет профиль, админ попадает в админку.

## Задачи

- [ ] `config.py`: чтение `settings.ini` в dataclass-ы (`BotConfig`, `DatabaseConfig`, `RedisConfig`, `TelethonConfig`, `DeepSeekConfig`, `CryptoBotConfig`)
- [ ] `tgbot/database`: async engine + sessionmaker, `Base`, модели `User`, `Profile`, `Category`, `UserCategory`, `Setting`
- [ ] Alembic: async `env.py`, первая миграция
- [ ] Сид категорий (дерево направлений) миграцией
- [ ] Репозитории: `UserRepo`, `CategoryRepo`, `SettingRepo`
- [ ] Middlewares: `DbSessionMiddleware`, `UserMiddleware` (регистрация + апдейт username), `BanMiddleware`
- [ ] `tgbot/utils/emoji.py`: ID премиум-эмодзи константами + хелпер `tg_emoji(id, fallback)`
- [ ] Хендлеры юзера: `/start` (главное меню), `👤 Профиль`, выбор направлений (дерево, галочки), «О себе» (FSM), `/terms`, `/support`
- [ ] Хендлеры админа: `/admin`, фильтр `IsAdmin`, главное меню админки (кнопки разделов-заглушек)
- [ ] `main.py`: Bot + Dispatcher + RedisStorage, роутеры, команды бота, логирование

## Готово, когда

- `alembic upgrade head` создаёт таблицы и категории
- `/start` создаёт юзера, повторный `/start` не дублирует
- Галочки направлений сохраняются, «О себе» сохраняется и показывается в профиле
- `/admin` открывается только для `admin_ids`
