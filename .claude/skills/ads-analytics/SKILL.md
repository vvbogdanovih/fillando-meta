---
name: ads-analytics
description: Живі дані Google Ads і GA4 для порад власнику — реклама, бюджет, ROAS, товари в Shopping, пошукові запити, канали трафіку, воронка «перегляд → кошик → оформлення → покупка», виручка проти даних Google. Використовувати, коли власник питає про рекламу, кампанії, витрати, конверсії, відвідуваність чи аналітику магазину.
---

# Google Ads і GA4: живі дані для порад

Коли власник просить пораду про рекламу, бюджет, ROAS чи товари в Shopping — **брати цифри
напряму з акаунта Google Ads**, а не просити CSV і не гадати. Доступ лише на читання; змінити
щось в акаунті звідси неможливо.

## Google Ads

```bash
cd repos/fillando-be

# Підсумок акаунта за період: кліки, витрати, цінність конверсій
yarn -s ads:totals 2026-12-01 2026-12-14

# Будь-який звіт мовою GAQL → JSON (кампанії, товари Shopping, пошукові запити, пристрої…)
yarn -s ads:query "SELECT campaign.name, metrics.cost_micros, metrics.clicks, metrics.conversions, metrics.conversions_value FROM campaign WHERE segments.date DURING LAST_30_DAYS"
yarn -s ads:query "SELECT segments.product_item_id, segments.product_title, metrics.cost_micros, metrics.clicks, metrics.conversions_value FROM shopping_performance_view WHERE segments.date BETWEEN '2026-12-01' AND '2026-12-14' ORDER BY metrics.cost_micros DESC LIMIT 50"
```

- Гроші в `ads:query` — у мікро: `cost_micros / 1 000 000` = гривні. Акаунт у UAH, час київський.
- Потрібні `GOOGLE_ADS_CUSTOMER_ID` і `GOOGLE_SERVICE_ACCOUNT_BASE64` у `repos/fillando-be/.env`
  (developer token не потрібен). Значення ключів нікуди не виводити.
- `segments.product_item_id` у Shopping — це `id` товару з фіда Merchant; `custom_label_0` — корінь
  категорії (FRD §24.1).
- **Цінність конверсій за даними Google ≠ виручка магазину**: Google рахує й незавершені
  замовлення та дописує конверсії до дня кліку ще ~30 днів. Реальні гроші — виконані й оплачені
  замовлення: `GET /admin/analytics` (вкладки «Фінанси / Реклама / Повторні покупки», FRD §9.6)
  або колекція `orders`. Для порад зіставляти обидва джерела; маржа магазину ≈ 20–25 %.
- Денні підсумки акаунта вже лежать у базі (`google_ads_days`): бекенд сам оновлює їх щогодини
  (`GoogleAdsSyncService`, потрібен `RUN_CRON=true`). Ручного імпорту CSV більше немає.
- Які SKU рекламуються, вирішує сторінка адмінки «Реклама товарів» (FRD §24.5,
  `repos/fillando-be/src/docs/ADS_CONTROL.md`); в акаунт Ads ніхто не пише.
- Чернетки аналізу й таблиці — у `tmp/ads/<дата>/`, не в репозиторії.

## Google Analytics 4

Поведінку відвідувачів (канали, сторінки входу, воронка «перегляд товару → кошик → оформлення →
покупка», товари) брати так само напряму з GA4 — теж лише на читання:

```bash
cd repos/fillando-be

# Будь-який звіт GA4: аргумент — тіло runReport у JSON, рядки повертаються пласкими
yarn -s ga:query '{"dateRanges":[{"startDate":"7daysAgo","endDate":"yesterday"}],"dimensions":[{"name":"sessionDefaultChannelGroup"}],"metrics":[{"name":"sessions"},{"name":"addToCarts"},{"name":"checkouts"},{"name":"ecommercePurchases"},{"name":"purchaseRevenue"}]}'
yarn -s ga:query --realtime '{"metrics":[{"name":"activeUsers"}]}'   # останні 30 хвилин
yarn -s ga:query --metadata                                          # усі виміри й метрики
```

- Потрібен `GOOGLE_ANALYTICS_PROPERTY_ID` (числовий ID ресурсу, не `G-…`) у `repos/fillando-be/.env`;
  ключ — той самий сервісний акаунт, у GA4 він має роль перегляду.
- `itemId` у GA4 — це SKU, той самий `id`, що у фіді Merchant і `segments.product_item_id` в Ads.
- GA4 бачить лише тих, кого зафіксував тег, а без згоди на cookie дані змодельовані. Дохід у GA4 —
  не виручка магазину; гроші — `GET /admin/analytics`.
