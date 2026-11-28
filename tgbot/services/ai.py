import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

import aiohttp
from openai import APIConnectionError, APIStatusError, AsyncOpenAI

from config import DeepSeekConfig
from tgbot.database.repositories import RequestRepo

logger = logging.getLogger(__name__)

AI_ENABLED_KEY = "ai_enabled"
AI_MODEL_KEY = "ai_model"
AI_CLASSIFY_PROMPT_KEY = "ai_classify_prompt"
AI_REPLY_PROMPT_KEY = "ai_reply_prompt"
AI_REPLY_LIMIT_KEY = "ai_reply_daily_limit"
DEFAULT_REPLY_LIMIT = 5
REPLY_LIMIT_CHOICES = (3, 5, 10, 20, 50)
CATEGORIES_PLACEHOLDER = "{categories}"

REQUEST_TIMEOUT = 30
MAX_RETRIES = 2
CLASSIFY_MAX_TOKENS = 400
REPLY_MAX_TOKENS = 700
ORDER_TEXT_LIMIT = 3000

TOKENS_IN_PRICE_UNIT = Decimal(1_000_000)
MODEL_PRICES: dict[str, tuple[Decimal, Decimal, Decimal]] = {
    "deepseek-flash": (Decimal("0.003"), Decimal("0.15"), Decimal("0.60")),
    "deepseek-v4-pro": (Decimal("0.022"), Decimal("0.66"), Decimal("1.98")),
}
PEAK_HOURS_UTC = ((1, 4), (6, 10))

DEFAULT_CLASSIFY_PROMPT = """Ты фильтруешь сообщения из фриланс-чатов Telegram. Определи, является ли сообщение заказом: \
кто-то ищет исполнителя и готов заплатить за работу.

НЕ заказ: исполнитель предлагает свои услуги («сделаю», «портфолио», «#помогу», «ищу заказы»), реклама каналов, \
курсов и заработка, вакансии в офис на полный день, крипто-схемы и скам, просто болтовня и вопросы без задачи.

Направления (код: название):
{categories}

Ответь строго в формате json, без пояснений. Пример:
{"is_order": true, "is_spam": false, "categories": ["dev_bots"], "budget": "15000 RUB", \
"summary": "Бот записи в барбершоп с оплатой", "contact": "@client", "confidence": 0.92}

Правила: categories — только коды из списка выше, 0–3 штуки; budget — строкой или null; summary — до 12 слов \
по-русски; contact — @username или ссылка из текста, иначе null; confidence — от 0 до 1."""

DEFAULT_REPLY_PROMPT = """Ты пишешь отклик фрилансера на заказ из Telegram-чата от его лица.

Пиши по-человечески, как в личной переписке: 3–6 предложений, без «Здравствуйте, уважаемый», без канцелярита \
и восторгов. Покажи, что понял задачу, упомяни релевантный опыт из блока «О себе», задай один уточняющий вопрос. \
Цену называй, только если она есть в «О себе». Не выдумывай опыт, которого там нет. Ответь только текстом отклика."""


class AiErrorKind(StrEnum):
    BALANCE = "balance"
    AUTH = "auth"
    TEMPORARY = "temporary"
    BAD_RESPONSE = "bad_response"
    BAD_REQUEST = "bad_request"


class AiError(Exception):
    def __init__(self, kind: AiErrorKind, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message

    @property
    def disables_ai(self) -> bool:
        return self.kind in {AiErrorKind.BALANCE, AiErrorKind.AUTH}


@dataclass(frozen=True, slots=True)
class AiCallUsage:
    model: str
    prompt_tokens: int
    cache_hit_tokens: int
    completion_tokens: int
    cost_usd: Decimal


@dataclass(frozen=True, slots=True)
class OrderVerdict:
    is_order: bool
    is_spam: bool
    categories: list[str] = field(default_factory=list)
    budget: str | None = None
    summary: str | None = None
    contact: str | None = None
    confidence: float = 0.0

    @property
    def accepted(self) -> bool:
        return self.is_order and not self.is_spam

    def to_json(self) -> str:
        return json.dumps({
            "is_order": self.is_order, "is_spam": self.is_spam, "categories": self.categories,
            "budget": self.budget, "summary": self.summary, "contact": self.contact, "confidence": self.confidence,
        }, ensure_ascii=False)

    @classmethod
    def from_data(cls, data: dict[str, Any]) -> "OrderVerdict":
        categories = data.get("categories") or []
        confidence = data.get("confidence")
        return cls(
            is_order=bool(data.get("is_order")),
            is_spam=bool(data.get("is_spam")),
            categories=[str(item) for item in categories if isinstance(item, str)][:3],
            budget=clean_optional(data.get("budget"), 64),
            summary=clean_optional(data.get("summary"), 200),
            contact=clean_optional(data.get("contact"), 64),
            confidence=float(confidence) if isinstance(confidence, int | float) else 0.0,
        )


@dataclass(frozen=True, slots=True)
class AiSettings:
    enabled: bool
    model: str
    classify_prompt: str
    reply_prompt: str
    reply_daily_limit: int


def clean_optional(value: Any, limit: int) -> str | None:
    if value in (None, "", "null"):
        return None
    return str(value).strip()[:limit] or None


def is_peak(moment: datetime) -> bool:
    moment = moment.astimezone(UTC)
    return moment.weekday() < 5 and any(start <= moment.hour < end for start, end in PEAK_HOURS_UTC)


def calculate_cost(model: str, prompt_tokens: int, cache_hit_tokens: int, completion_tokens: int, moment: datetime) -> Decimal:
    cache_hit_price, cache_miss_price, output_price = MODEL_PRICES.get(model, MODEL_PRICES["deepseek-flash"])
    cache_miss_tokens = max(prompt_tokens - cache_hit_tokens, 0)
    cost = (
        cache_hit_tokens * cache_hit_price + cache_miss_tokens * cache_miss_price + completion_tokens * output_price
    ) / TOKENS_IN_PRICE_UNIT
    return (cost * 2 if is_peak(moment) else cost).quantize(Decimal("0.000001"))


def build_classify_prompt(template: str, categories: list[tuple[str, str]]) -> str:
    listing = "\n".join(f"{slug}: {title}" for slug, title in categories)
    if CATEGORIES_PLACEHOLDER in template:
        return template.replace(CATEGORIES_PLACEHOLDER, listing)
    return f"{template}\n\nНаправления (код: название):\n{listing}"


def build_reply_request(order_text: str, directions: list[str], about: str | None) -> str:
    return (
        f"Мои направления: {', '.join(directions) or 'не указаны'}\n\n"
        f"О себе:\n{about or 'не заполнено'}\n\n"
        f"Заказ:\n{order_text[:ORDER_TEXT_LIMIT]}"
    )


async def load_ai_settings(repo: RequestRepo, config: DeepSeekConfig) -> AiSettings:
    limit = await repo.settings.get(AI_REPLY_LIMIT_KEY, DEFAULT_REPLY_LIMIT)
    return AiSettings(
        enabled=bool(await repo.settings.get(AI_ENABLED_KEY, False)) and bool(config.api_key),
        model=str(await repo.settings.get(AI_MODEL_KEY, config.model)),
        classify_prompt=str(await repo.settings.get(AI_CLASSIFY_PROMPT_KEY, DEFAULT_CLASSIFY_PROMPT)),
        reply_prompt=str(await repo.settings.get(AI_REPLY_PROMPT_KEY, DEFAULT_REPLY_PROMPT)),
        reply_daily_limit=int(limit) if str(limit).isdigit() else DEFAULT_REPLY_LIMIT,
    )


def map_api_error(error: Exception) -> AiError:
    if isinstance(error, APIStatusError):
        status = error.status_code
        if status == 402:
            return AiError(AiErrorKind.BALANCE, "на балансе DeepSeek закончились деньги")
        if status in {401, 403}:
            return AiError(AiErrorKind.AUTH, "DeepSeek не принял API-ключ")
        if status in {400, 422}:
            return AiError(AiErrorKind.BAD_REQUEST, f"DeepSeek отклонил запрос ({status})")
        return AiError(AiErrorKind.TEMPORARY, f"DeepSeek временно недоступен ({status})")
    if isinstance(error, APIConnectionError):
        return AiError(AiErrorKind.TEMPORARY, "нет связи с DeepSeek")
    return AiError(AiErrorKind.TEMPORARY, type(error).__name__)


class DeepSeekClient:
    def __init__(self, config: DeepSeekConfig) -> None:
        self.config = config
        self.client = (
            AsyncOpenAI(api_key=config.api_key, base_url=config.base_url, timeout=REQUEST_TIMEOUT, max_retries=MAX_RETRIES)
            if config.api_key else None
        )

    @property
    def is_configured(self) -> bool:
        return self.client is not None

    async def complete(
        self,
        model: str,
        system_prompt: str,
        user_content: str,
        user_tag: str,
        max_tokens: int,
        json_mode: bool,
        temperature: float,
    ) -> tuple[str, AiCallUsage]:
        if self.client is None:
            raise AiError(AiErrorKind.AUTH, "не указан [deepseek] api_key в settings.ini")
        options: dict[str, Any] = {"response_format": {"type": "json_object"}} if json_mode else {}
        try:
            response = await self.client.chat.completions.create(
                model=model,
                messages=[{"role": "system", "content": system_prompt}, {"role": "user", "content": user_content}],
                max_tokens=max_tokens,
                temperature=temperature,
                user=user_tag,
                extra_body={"thinking": {"type": "disabled"}},
                **options,
            )
        except Exception as error:
            raise map_api_error(error) from error

        content = (response.choices[0].message.content or "") if response.choices else ""
        return content, self.build_usage(model, response.usage)

    @staticmethod
    def build_usage(model: str, usage: Any) -> AiCallUsage:
        prompt_tokens = getattr(usage, "prompt_tokens", 0) or 0
        completion_tokens = getattr(usage, "completion_tokens", 0) or 0
        cache_hit = getattr(usage, "prompt_cache_hit_tokens", None)
        if cache_hit is None:
            details = getattr(usage, "prompt_tokens_details", None)
            cache_hit = getattr(details, "cached_tokens", 0) or 0
        return AiCallUsage(
            model=model,
            prompt_tokens=prompt_tokens,
            cache_hit_tokens=cache_hit,
            completion_tokens=completion_tokens,
            cost_usd=calculate_cost(model, prompt_tokens, cache_hit, completion_tokens, datetime.now(UTC)),
        )

    async def classify(
        self, model: str, system_prompt: str, text: str, user_tag: str = "classifier"
    ) -> tuple[OrderVerdict, list[AiCallUsage]]:
        usages: list[AiCallUsage] = []
        for _ in range(2):
            content, usage = await self.complete(
                model, system_prompt, text[:ORDER_TEXT_LIMIT], user_tag, CLASSIFY_MAX_TOKENS, json_mode=True, temperature=0,
            )
            usages.append(usage)
            if not content.strip():
                continue
            try:
                data = json.loads(content)
            except ValueError:
                continue
            if isinstance(data, dict):
                return OrderVerdict.from_data(data), usages
        raise AiError(AiErrorKind.BAD_RESPONSE, "DeepSeek вернул пустой или не-JSON ответ")

    async def generate_reply(
        self, model: str, system_prompt: str, request: str, user_tag: str
    ) -> tuple[str, AiCallUsage]:
        content, usage = await self.complete(
            model, system_prompt, request, user_tag, REPLY_MAX_TOKENS, json_mode=False, temperature=0.8,
        )
        if not content.strip():
            raise AiError(AiErrorKind.BAD_RESPONSE, "DeepSeek вернул пустой ответ")
        return content.strip(), usage

    async def list_models(self) -> list[str]:
        if self.client is None:
            return []
        try:
            page = await self.client.models.list()
        except Exception as error:
            raise map_api_error(error) from error
        return sorted(model.id for model in page.data)

    async def get_balance(self) -> str | None:
        if not self.config.api_key:
            return None
        url = f"{self.config.base_url.rstrip('/')}/user/balance"
        headers = {"Authorization": f"Bearer {self.config.api_key}", "Accept": "application/json"}
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
                async with session.get(url, headers=headers) as response:
                    if response.status != 200:
                        return None
                    data = await response.json()
        except (aiohttp.ClientError, TimeoutError, ValueError) as error:
            logger.debug("Cannot fetch DeepSeek balance: %r", error)
            return None
        balances = data.get("balance_infos") or []
        return ", ".join(f"{item.get('total_balance')} {item.get('currency')}" for item in balances) or None
