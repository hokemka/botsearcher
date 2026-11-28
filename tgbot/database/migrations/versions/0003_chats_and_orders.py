"""chats and orders

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-28 21:06:23.789415

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "dev_web": (
        "сайт",
        "лендинг",
        "landing",
        "веб-сервис",
        "веб сервис",
        "веб-приложени",
        "frontend",
        "фронтенд",
        "бэкенд",
        "backend",
        "верстк",
        "сверстать",
        "django",
        "laravel",
        "react",
        "vue",
        "next.js",
        "php",
        "интернет-магазин",
        "интернет магазин",
    ),
    "dev_bots": (
        "бот",
        "телеграм бот",
        "телеграм-бот",
        "тг бот",
        "тг-бот",
        "telegram bot",
        "aiogram",
        "чат-бот",
        "чатбот",
    ),
    "dev_scripts": (
        "скрипт",
        "парсер",
        "парсинг",
        "спарсить",
        "автоматизац",
        "selenium",
        "playwright",
        "scraper",
        "scraping",
        "макрос",
        "чекер",
        "софт",
    ),
    "dev_miniapps": (
        "mini app",
        "miniapp",
        "мини-апп",
        "мини апп",
        "мини-приложени",
        "мини приложени",
        "webapp",
        "web app",
        "tma",
    ),
    "dev_mobile": (
        "мобильное приложени",
        "мобильного приложени",
        "android",
        "андроид",
        "ios",
        "flutter",
        "react native",
        "kotlin",
        "swift",
        "apk",
    ),
    "dev_desktop": ("десктоп", "desktop", "приложение для windows", "программу для windows", "electron", "pyqt", "exe"),
    "dev_nocode": (
        "tilda",
        "тильд",
        "wordpress",
        "вордпресс",
        "битрикс",
        "bitrix",
        "webflow",
        "no-code",
        "nocode",
        "taplink",
        "shopify",
        "opencart",
        "конструктор сайт",
    ),
    "dev_ai": (
        "нейросет",
        "chatgpt",
        "gpt",
        "openai",
        "llm",
        "ии-агент",
        "ии агент",
        "ai агент",
        "ai-агент",
        "машинное обучени",
        "computer vision",
        "deepseek",
        "rag",
    ),
    "design_uiux": (
        "ui/ux",
        "ui ux",
        "uiux",
        "figma",
        "фигм",
        "дизайн сайта",
        "дизайн приложени",
        "прототип",
        "дизайн интерфейс",
    ),
    "design_logo": ("логотип", "лого", "айдентик", "фирменный стиль", "брендбук", "нейминг"),
    "design_banners": (
        "баннер",
        "креатив",
        "обложк",
        "превью",
        "инфографик",
        "карточки для маркетплейс",
        "карточки товар",
        "карточку товар",
        "wildberries",
        "вайлдберриз",
        "озон",
        "ozon",
    ),
    "design_presentations": ("презентаци", "pitch deck", "питч-дек", "питч дек"),
    "design_3d": ("3d", "3д", "blender", "блендер", "иллюстраци", "рендер", "моделировани"),
    "texts_copywriting": (
        "копирайт",
        "написать текст",
        "написать стать",
        "статьи",
        "статью",
        "статей",
        "рерайт",
        "seo-текст",
        "описание товар",
        "контент-план",
        "контент план",
        "лонгрид",
    ),
    "texts_translation": ("перевод", "перевести", "переводчик", "translation", "локализац"),
    "texts_scripts": ("сценари", "сценарист", "скрипт для видео", "скрипт продаж"),
    "video_editing": (
        "монтаж",
        "смонтировать",
        "видеомонтаж",
        "reels",
        "рилс",
        "shorts",
        "тикток",
        "tiktok",
        "видеоролик",
        "ролик",
        "youtube",
        "ютуб",
    ),
    "video_motion": ("моушн", "motion", "анимаци", "after effects", "анимированн"),
    "video_audio": ("озвучк", "озвучить", "диктор", "сведени", "звукорежисс", "подкаст", "джингл"),
    "marketing_smm": (
        "smm",
        "смм",
        "ведение инстаграм",
        "ведение канала",
        "ведение соцсет",
        "ведение группы",
        "сторис",
        "контент для соцсет",
    ),
    "marketing_target": (
        "таргет",
        "таргетолог",
        "facebook ads",
        "vk ads",
        "реклама вк",
        "реклама в вк",
        "таргетированн",
    ),
    "marketing_seo": ("seo", "сео", "продвижение сайта", "вывести в топ", "поисковое продвижени"),
    "marketing_context": ("контекстн", "яндекс директ", "яндекс.директ", "директолог", "google ads", "гугл реклам"),
    "marketing_tg_ads": (
        "реклама в телеграм",
        "реклама в тг",
        "закуп рекламы",
        "закупка рекламы",
        "закупщик",
        "посевы",
        "telegram ads",
        "tg ads",
        "продвижение канала",
        "продвижение тг",
    ),
}


def seed_category_keywords(keywords: dict[str, tuple[str, ...]]) -> None:
    categories = sa.table("categories", sa.column("slug", sa.String), sa.column("keywords", postgresql.ARRAY(sa.Text)))
    for slug, words in keywords.items():
        op.execute(categories.update().where(categories.c.slug == slug).values(keywords=list(words)))


revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "chats",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), server_default="chat", nullable=False),
        sa.Column("tg_id", sa.BigInteger(), nullable=True),
        sa.Column("username", sa.String(length=64), nullable=True),
        sa.Column("invite_hash", sa.String(length=64), nullable=True),
        sa.Column("folder_slug", sa.String(length=64), nullable=True),
        sa.Column("title", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("status_error", sa.Text(), nullable=True),
        sa.Column("messages_count", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("orders_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("spam_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_message_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chats")),
        sa.UniqueConstraint("tg_id", name=op.f("uq_chats_tg_id")),
    )
    op.create_index(op.f("ix_chats_folder_slug"), "chats", ["folder_slug"], unique=False)
    op.create_index(op.f("ix_chats_invite_hash"), "chats", ["invite_hash"], unique=False)
    op.create_index(op.f("ix_chats_username"), "chats", ["username"], unique=False)
    op.create_table(
        "account_chats",
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("chat_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="queued", nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("queued_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["account_id"], ["accounts.id"], name=op.f("fk_account_chats_account_id_accounts"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["chat_id"], ["chats.id"], name=op.f("fk_account_chats_chat_id_chats"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("account_id", "chat_id", name=op.f("pk_account_chats")),
    )
    op.create_index(op.f("ix_account_chats_chat_id"), "account_chats", ["chat_id"], unique=False)
    op.create_table(
        "orders",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("chat_id", sa.Integer(), nullable=True),
        sa.Column("chat_tg_id", sa.BigInteger(), nullable=False),
        sa.Column("msg_id", sa.BigInteger(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=True),
        sa.Column("author_id", sa.BigInteger(), nullable=True),
        sa.Column("author_username", sa.String(length=64), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("text_hash", sa.String(length=40), nullable=False),
        sa.Column("contacts", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False),
        sa.Column("category_ids", postgresql.ARRAY(sa.Integer()), server_default="{}", nullable=False),
        sa.Column("budget", sa.String(length=64), nullable=True),
        sa.Column("link", sa.String(length=255), nullable=True),
        sa.Column("recipients", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["account_id"], ["accounts.id"], name=op.f("fk_orders_account_id_accounts"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["chat_id"], ["chats.id"], name=op.f("fk_orders_chat_id_chats"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_orders")),
        sa.UniqueConstraint("chat_tg_id", "msg_id", name="uq_orders_message"),
    )
    op.create_index(op.f("ix_orders_chat_id"), "orders", ["chat_id"], unique=False)
    op.create_index(op.f("ix_orders_text_hash"), "orders", ["text_hash"], unique=False)
    op.create_table(
        "deliveries",
        sa.Column("order_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("feedback", sa.String(length=16), nullable=True),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], name=op.f("fk_deliveries_order_id_orders"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_deliveries_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("order_id", "user_id", name=op.f("pk_deliveries")),
    )
    op.create_index(op.f("ix_deliveries_user_id"), "deliveries", ["user_id"], unique=False)
    seed_category_keywords(CATEGORY_KEYWORDS)


def downgrade() -> None:
    seed_category_keywords({slug: () for slug in CATEGORY_KEYWORDS})
    op.drop_index(op.f("ix_deliveries_user_id"), table_name="deliveries")
    op.drop_table("deliveries")
    op.drop_index(op.f("ix_orders_text_hash"), table_name="orders")
    op.drop_index(op.f("ix_orders_chat_id"), table_name="orders")
    op.drop_table("orders")
    op.drop_index(op.f("ix_account_chats_chat_id"), table_name="account_chats")
    op.drop_table("account_chats")
    op.drop_index(op.f("ix_chats_username"), table_name="chats")
    op.drop_index(op.f("ix_chats_invite_hash"), table_name="chats")
    op.drop_index(op.f("ix_chats_folder_slug"), table_name="chats")
    op.drop_table("chats")
