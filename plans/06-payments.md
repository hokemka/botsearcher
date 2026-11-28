# Этап 6 — Монетизация

**Цель:** подписка продаётся за Stars и через CryptoBot. Справка — `plan.md`, разделы C и D.

## Задачи

- [ ] Модели `Tariff`, `Subscription`, `Payment` + миграция, сид тарифов
- [ ] `tgbot/services/subscriptions.py`: активная подписка, триал 3 дня, продление, лимиты Free/Pro
- [ ] Free-лимиты в `processor.py`: задержка 15 мин, N заказов в день, 1 направление
- [ ] Stars: `send_invoice` (разовые), `create_invoice_link` с `subscription_period=2592000` (месяц), `pre_checkout_query` ≤ 10с, `successful_payment` → активация, идемпотентность по `telegram_payment_charge_id`
- [ ] `/paysupport`, отмена автопродления (`edit_user_star_subscription`), возврат из админки (`refund_star_payment`)
- [ ] `tgbot/services/cryptopay.py`: клиент на aiohttp (`createInvoice`, `getInvoices`, `deleteInvoice`, `getMe`), тестнет-флаг
- [ ] CryptoBot: инвойс в фиате → [Оплатить] [Проверить оплату] + фоновый поллинг раз в 45с; флаг `cryptobot_enabled`
- [ ] Напоминание за сутки до окончания подписки, отключение по истечении
- [ ] Админка `💳 Тарифы`: цены, выдать подписку, возвраты Stars, баланс Stars, вкл/выкл CryptoBot

## Готово, когда

- Stars (тестовая среда): оплата → подписка активна, повторный апдейт не дублирует
- CryptoBot (тестнет): инвойс → оплата → поллинг активирует подписку
- Free получает заказы с задержкой, Pro — сразу
