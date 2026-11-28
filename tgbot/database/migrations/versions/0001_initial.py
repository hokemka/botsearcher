"""initial

Revision ID: 0001
Revises:
Create Date: 2026-11-28 18:07:02.947545

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CATEGORY_TREE: tuple[tuple[str, str, tuple[tuple[str, str], ...]], ...] = (
    ("dev", "Разработка", (
        ("dev_web", "Сайты и веб-сервисы"),
        ("dev_bots", "Telegram-боты"),
        ("dev_scripts", "Скрипты и парсеры"),
        ("dev_miniapps", "Mini Apps"),
        ("dev_mobile", "Мобильные приложения"),
        ("dev_desktop", "Десктоп"),
        ("dev_nocode", "No-code и CMS"),
        ("dev_ai", "ИИ и нейросети"),
    )),
    ("design", "Дизайн", (
        ("design_uiux", "UI/UX"),
        ("design_logo", "Логотипы и айдентика"),
        ("design_banners", "Баннеры и креативы"),
        ("design_presentations", "Презентации"),
        ("design_3d", "3D и иллюстрации"),
    )),
    ("texts", "Тексты", (
        ("texts_copywriting", "Копирайтинг"),
        ("texts_translation", "Переводы"),
        ("texts_scripts", "Сценарии"),
    )),
    ("video", "Видео и аудио", (
        ("video_editing", "Монтаж"),
        ("video_motion", "Моушн-дизайн"),
        ("video_audio", "Озвучка и звук"),
    )),
    ("marketing", "Маркетинг", (
        ("marketing_smm", "SMM"),
        ("marketing_target", "Таргет"),
        ("marketing_seo", "SEO"),
        ("marketing_context", "Контекстная реклама"),
        ("marketing_tg_ads", "Реклама в Telegram"),
    )),
)


def seed_categories() -> None:
    categories = sa.table(
        "categories",
        sa.column("id", sa.Integer),
        sa.column("parent_id", sa.Integer),
        sa.column("slug", sa.String),
        sa.column("title", sa.String),
        sa.column("sort", sa.SmallInteger),
    )
    bind = op.get_bind()
    for root_sort, (root_slug, root_title, children) in enumerate(CATEGORY_TREE):
        parent_id = bind.execute(
            sa.insert(categories)
            .values(slug=root_slug, title=root_title, sort=root_sort)
            .returning(categories.c.id)
        ).scalar_one()
        op.bulk_insert(categories, [
            {"parent_id": parent_id, "slug": slug, "title": title, "sort": sort}
            for sort, (slug, title) in enumerate(children)
        ])


def upgrade() -> None:
    op.create_table(
        "categories",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("parent_id", sa.Integer(), nullable=True),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=64), nullable=False),
        sa.Column("keywords", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False),
        sa.Column("sort", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.ForeignKeyConstraint(
            ["parent_id"], ["categories.id"], name=op.f("fk_categories_parent_id_categories"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_categories")),
        sa.UniqueConstraint("slug", name=op.f("uq_categories_slug")),
    )
    op.create_index(op.f("ix_categories_parent_id"), "categories", ["parent_id"], unique=False)
    op.create_table(
        "settings",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("value", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_settings")),
    )
    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("username", sa.String(length=32), nullable=True),
        sa.Column("first_name", sa.String(length=128), nullable=False),
        sa.Column("balance", sa.Numeric(precision=12, scale=2), server_default="0", nullable=False),
        sa.Column("is_banned", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("blocked_bot", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
    )
    op.create_index(op.f("ix_users_username"), "users", ["username"], unique=False)
    op.create_table(
        "profiles",
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("about", sa.Text(), nullable=True),
        sa.Column("keywords", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False),
        sa.Column("minus_words", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False),
        sa.Column("notify", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("quiet_from", sa.SmallInteger(), nullable=True),
        sa.Column("quiet_to", sa.SmallInteger(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_profiles_user_id_users"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_profiles")),
    )
    op.create_table(
        "user_categories",
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["category_id"], ["categories.id"], name=op.f("fk_user_categories_category_id_categories"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_user_categories_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("user_id", "category_id", name=op.f("pk_user_categories")),
    )
    op.create_index(op.f("ix_user_categories_category_id"), "user_categories", ["category_id"], unique=False)
    seed_categories()


def downgrade() -> None:
    op.drop_index(op.f("ix_user_categories_category_id"), table_name="user_categories")
    op.drop_table("user_categories")
    op.drop_table("profiles")
    op.drop_index(op.f("ix_users_username"), table_name="users")
    op.drop_table("users")
    op.drop_table("settings")
    op.drop_index(op.f("ix_categories_parent_id"), table_name="categories")
    op.drop_table("categories")
