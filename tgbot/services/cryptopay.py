import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import aiohttp

from config import CryptoBotConfig
from tgbot.database.models import Payment, PaymentProvider, PaymentStatus, SubscriptionSource, Tariff
from tgbot.database.repositories import RequestRepo
from tgbot.services.payments_stars import InvoicePayload
from tgbot.services.subscriptions import extend_subscription

logger = logging.getLogger(__name__)

MAINNET_URL = "https://pay.crypt.bot/api"
TESTNET_URL = "https://testnet-pay.crypt.bot/api"
REQUEST_TIMEOUT = 15
INVOICE_TTL = timedelta(hours=1)
ACCEPTED_ASSETS = "USDT,TON,BTC,ETH,LTC,USDC,TRX"


class CryptoPayError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class CryptoInvoice:
    invoice_id: int
    status: str
    pay_url: str | None
    amount: str
    payload: str | None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> "CryptoInvoice":
        return cls(
            invoice_id=int(data["invoice_id"]),
            status=str(data.get("status", "")),
            pay_url=data.get("bot_invoice_url") or data.get("mini_app_invoice_url") or data.get("pay_url"),
            amount=str(data.get("amount", "")),
            payload=data.get("payload"),
        )


class CryptoPayClient:
    def __init__(self, config: CryptoBotConfig) -> None:
        self.token = config.token
        self.base_url = TESTNET_URL if config.testnet else MAINNET_URL

    @property
    def is_configured(self) -> bool:
        return bool(self.token)

    async def call(self, method: str, **params: Any) -> Any:
        if not self.token:
            raise CryptoPayError("не указан [cryptobot] token")
        body = {key: value for key, value in params.items() if value is not None}
        headers = {"Crypto-Pay-API-Token": self.token}
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT)) as session:
                async with session.post(f"{self.base_url}/{method}", json=body, headers=headers) as response:
                    data = await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as error:
            raise CryptoPayError(f"нет связи с CryptoBot: {type(error).__name__}") from error
        if not isinstance(data, dict) or not data.get("ok"):
            error = data.get("error", {}) if isinstance(data, dict) else {}
            raise CryptoPayError(f"CryptoBot: {error.get('name') or error.get('code') or 'неизвестная ошибка'}")
        return data["result"]

    async def get_me(self) -> dict[str, Any]:
        return await self.call("getMe")

    async def create_invoice(
        self, amount: Decimal, fiat: str, description: str, payload: str, return_url: str | None
    ) -> CryptoInvoice:
        result = await self.call(
            "createInvoice",
            currency_type="fiat",
            fiat=fiat,
            amount=f"{amount:.2f}",
            accepted_assets=ACCEPTED_ASSETS,
            description=description[:1024],
            payload=payload,
            expires_in=int(INVOICE_TTL.total_seconds()),
            allow_comments=False,
            paid_btn_name="openBot" if return_url else None,
            paid_btn_url=return_url,
        )
        return CryptoInvoice.from_api(result)

    async def get_invoices(self, invoice_ids: list[int]) -> list[CryptoInvoice]:
        if not invoice_ids:
            return []
        result = await self.call("getInvoices", invoice_ids=",".join(str(item) for item in invoice_ids))
        return [CryptoInvoice.from_api(item) for item in result.get("items", [])]


async def create_crypto_payment(
    repo: RequestRepo, client: CryptoPayClient, user_id: int, tariff: Tariff, bot_username: str | None
) -> Payment:
    if tariff.price_fiat is None:
        raise CryptoPayError("у тарифа не задана цена в валюте")
    payload = InvoicePayload(tariff.id, user_id).dumps()
    invoice = await client.create_invoice(
        amount=tariff.price_fiat,
        fiat=tariff.fiat,
        description=f"{tariff.title}: заказы мгновенно, все направления и ИИ-отклики на {tariff.days} дн.",
        payload=payload,
        return_url=f"https://t.me/{bot_username}" if bot_username else None,
    )
    return await repo.payments.add(Payment(
        user_id=user_id,
        tariff_id=tariff.id,
        provider=PaymentProvider.CRYPTOBOT.value,
        external_id=str(invoice.invoice_id),
        amount=tariff.price_fiat,
        currency=tariff.fiat,
        status=PaymentStatus.PENDING.value,
        payload=payload,
        invoice_url=invoice.pay_url,
    ))


async def activate_crypto_payment(repo: RequestRepo, payment: Payment) -> datetime | None:
    if not await repo.payments.mark_paid_if_pending(payment.id, datetime.now(UTC)):
        return None
    tariff = await repo.tariffs.get(payment.tariff_id) if payment.tariff_id else None
    return await extend_subscription(
        repo,
        payment.user_id,
        days=tariff.days if tariff else 30,
        source=SubscriptionSource.CRYPTO,
        tariff_id=payment.tariff_id,
        payment_id=payment.id,
    )


async def sync_crypto_payments(
    repo: RequestRepo, client: CryptoPayClient, payments: list[Payment]
) -> list[tuple[Payment, datetime]]:
    by_invoice = {int(payment.external_id): payment for payment in payments if payment.external_id.isdigit()}
    activated = []
    for invoice in await client.get_invoices(list(by_invoice)):
        payment = by_invoice.get(invoice.invoice_id)
        if payment is None:
            continue
        if invoice.status == "paid":
            expires_at = await activate_crypto_payment(repo, payment)
            if expires_at is not None:
                activated.append((payment, expires_at))
        elif invoice.status == "expired":
            payment.status = PaymentStatus.EXPIRED
    return activated
