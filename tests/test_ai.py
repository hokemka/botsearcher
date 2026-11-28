from datetime import UTC, datetime
from decimal import Decimal

from tgbot.services.ai import OrderVerdict, build_classify_prompt, calculate_cost, is_peak


def test_peak_hours_only_on_weekdays() -> None:
    assert is_peak(datetime(2026, 11, 30, 2, 30, tzinfo=UTC))
    assert is_peak(datetime(2026, 11, 30, 9, 59, tzinfo=UTC))
    assert not is_peak(datetime(2026, 11, 30, 4, 0, tzinfo=UTC))
    assert not is_peak(datetime(2026, 11, 29, 2, 30, tzinfo=UTC))


def test_cost_uses_cache_hits_and_doubles_at_peak() -> None:
    off_peak = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
    peak = datetime(2026, 11, 30, 7, 0, tzinfo=UTC)
    cost = calculate_cost("deepseek-flash", 1_000_000, 400_000, 1_000_000, off_peak)
    assert cost == Decimal("0.691200")
    assert calculate_cost("deepseek-flash", 1_000_000, 400_000, 1_000_000, peak) == Decimal("1.382400")
    assert calculate_cost("unknown-model", 1_000_000, 0, 0, off_peak) == Decimal("0.150000")


def test_verdict_parsing_is_defensive() -> None:
    verdict = OrderVerdict.from_data({
        "is_order": True, "is_spam": False, "categories": ["dev_bots", 5, "dev_web", "a", "b"],
        "budget": "15000 RUB", "summary": "null", "contact": None, "confidence": 0.9,
    })
    assert verdict.accepted
    assert verdict.categories == ["dev_bots", "dev_web", "a"]
    assert verdict.summary is None and verdict.contact is None
    assert OrderVerdict.from_data({"is_order": True, "is_spam": True}).accepted is False
    assert OrderVerdict.from_data({"is_order": False}).accepted is False


def test_classify_prompt_contains_categories() -> None:
    prompt = build_classify_prompt("Список:\n{categories}\njson", [("dev_bots", "Боты"), ("dev_web", "Сайты")])
    assert "dev_bots: Боты\ndev_web: Сайты" in prompt
    assert "dev_bots: Боты" in build_classify_prompt("без плейсхолдера", [("dev_bots", "Боты")])
