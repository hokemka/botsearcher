import re
from dataclasses import dataclass
from enum import StrEnum

from tgbot.database.repositories import RequestRepo
from tgbot.services.text import compile_words, find_words

STOP_WORDS_KEY = "stop_words"
TRIGGER_WORDS_KEY = "trigger_words"
MIN_ORDER_LENGTH = 30
MAX_ORDER_LENGTH = 3000

DEFAULT_STOP_WORDS: tuple[str, ...] = (
    "сделаю", "выполню", "разработаю", "возьму заказ", "беру заказ", "ищу заказ", "ищу клиент", "ищу работу",
    "ищу подработку", "ищу проект", "портфолио", "#помогу", "#услуги", "#резюме", "#ищуработу", "#ищу_работу",
    "#исполнитель", "предлагаю услуг", "предлагаю свои услуг", "мои услуги", "оказываю услуг", "наши услуги",
    "обращайтесь", "пишите в лс", "пиши в лс", "стучите в лс", "опыт работы более", "заработок", "заработать",
    "пассивный доход", "без вложений", "инвестиц", "подпишись", "подписывайтесь", "переходи по ссылке",
    "реферальн", "промокод", "розыгрыш", "казино", "ставки на спорт", "бесплатный курс", "обучу",
)

DEFAULT_TRIGGER_WORDS: tuple[str, ...] = (
    "нужен", "нужна", "нужно", "нужны", "ищу", "ищем", "требуется", "требуются", "кто сделает", "кто может",
    "кто умеет", "кто возьмется", "кто напишет", "сделать", "разработать", "написать", "тз", "техзадани",
    "техническое задание", "бюджет", "оплата", "оплачу", "заплачу", "плачу", "задача", "заказ", "срочно",
    "подскажите кто", "есть работа", "есть задача", "есть проект", "в поиске",
)


class FilterVerdict(StrEnum):
    OK = "ok"
    TOO_SHORT = "too_short"
    TOO_LONG = "too_long"
    SPAM = "spam"
    NO_TRIGGER = "no_trigger"


@dataclass(frozen=True, slots=True)
class OrderFilters:
    stop_pattern: re.Pattern[str] | None
    trigger_pattern: re.Pattern[str] | None

    def check(self, text: str) -> FilterVerdict:
        length = len(text.strip())
        if length < MIN_ORDER_LENGTH:
            return FilterVerdict.TOO_SHORT
        if length > MAX_ORDER_LENGTH:
            return FilterVerdict.TOO_LONG
        if find_words(self.stop_pattern, text):
            return FilterVerdict.SPAM
        if self.trigger_pattern is not None and not find_words(self.trigger_pattern, text):
            return FilterVerdict.NO_TRIGGER
        return FilterVerdict.OK


def build_filters(stop_words: list[str], trigger_words: list[str]) -> OrderFilters:
    return OrderFilters(stop_pattern=compile_words(stop_words), trigger_pattern=compile_words(trigger_words))


async def load_filters(repo: RequestRepo) -> OrderFilters:
    stop_words = await repo.settings.get(STOP_WORDS_KEY, list(DEFAULT_STOP_WORDS))
    trigger_words = await repo.settings.get(TRIGGER_WORDS_KEY, list(DEFAULT_TRIGGER_WORDS))
    return build_filters(list(stop_words), list(trigger_words))
