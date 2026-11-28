import re
from dataclasses import dataclass

from tgbot.database.repositories import RequestRepo
from tgbot.services.text import compile_words, find_words


@dataclass(frozen=True, slots=True)
class CategoryRule:
    id: int
    title: str
    pattern: re.Pattern[str]


@dataclass(frozen=True, slots=True)
class CategoryMatcher:
    rules: tuple[CategoryRule, ...]

    def match(self, text: str) -> list[int]:
        return [rule.id for rule in self.rules if find_words(rule.pattern, text)]

    def title(self, category_id: int) -> str | None:
        return next((rule.title for rule in self.rules if rule.id == category_id), None)


@dataclass(frozen=True, slots=True)
class Recipient:
    user_id: int
    category_id: int | None
    keyword: str | None


async def load_category_matcher(repo: RequestRepo) -> CategoryMatcher:
    rules = []
    for category in await repo.categories.with_keywords():
        pattern = compile_words(category.keywords)
        if pattern is not None:
            rules.append(CategoryRule(id=category.id, title=category.title, pattern=pattern))
    return CategoryMatcher(rules=tuple(rules))


async def find_recipients(repo: RequestRepo, text: str, category_ids: list[int]) -> list[Recipient]:
    recipients = []
    for candidate in await repo.users.notification_candidates(category_ids):
        if find_words(compile_words(candidate.minus_words), text):
            continue
        if candidate.matched_category_ids:
            ordered = [category_id for category_id in category_ids if category_id in candidate.matched_category_ids]
            recipients.append(Recipient(user_id=candidate.user_id, category_id=ordered[0], keyword=None))
            continue
        keywords = find_words(compile_words(candidate.keywords), text)
        if keywords:
            recipients.append(Recipient(user_id=candidate.user_id, category_id=None, keyword=keywords[0]))
    return recipients
