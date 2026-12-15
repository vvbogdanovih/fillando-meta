# CLAUDE.md — Fillando Meta Repository

Це мета-репозиторій для керування розробкою **Fillando** — інтернет-магазину витратних матеріалів для 3D-друку.

---

## Scope

Fillando складається з двох child-репозиторіїв (і одного локального інструмента):

| Repo | Directory | Stack | GitHub |
|------|-----------|-------|--------|
| **Backend** | `repos/fillando-be/` | NestJS, MongoDB (Mongoose), JWT, Argon2, S3, Resend, Nova Post API | `vvbogdanovih/fillando-be` |
| **Frontend** | `repos/fillando-fe/` | Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS 4, Zustand, React Query, React Hook Form + Zod | `vvbogdanovih/fillando-fe` |
| **Prom mirror** (локальний інструмент) | `repos/fillando-prom-mirror/` | Next.js 16, TypeScript, `node:sqlite` | — (лише локально, не в `repos.manifest`) |

Child repos клонуються в директорію `repos/` (керується через `repos.manifest` + `scripts/clone-all.sh`) і **gitignored** в мета-репо. Кожен має власний remote і CLAUDE.md з деталями.
`fillando-prom-mirror` — локальна копія Prom-магазину NicePrice, розкладена за деревом Fillando, для
перегляду асортименту й набору партій prom-import; repo без remote, тому `clone-all.sh` його не бачить.

---

## Layout

```
fillando-meta/                ← мета-репо (цей git)
├── CLAUDE.md                 ← ви тут
├── AGENTS.md                 ← вказівник на CLAUDE.md для інших агентів
├── README.md                 ← quick start
├── CONTRIBUTING.md           ← онбординг + як ми працюємо
├── .editorconfig             ← спільні правила форматування
├── .gitignore                ← ігнорить /repos/, .env
├── .claude/skills/           ← скіли проєкту (prom-import — підготовка товарів із Prom у tmp/products/)
├── repos.manifest            ← канонічний список child repos (url + branch)
├── docs/
│   ├── README.md             ← індекс документації
│   ├── requirements/FRD.md   ← єдине джерело правди щодо функціоналу
│   ├── architecture/         ← domain-model, state-machines
│   ├── adr/                  ← Architecture Decision Records (0001+)
│   ├── designs/              ← Technical Designs (TD)
│   ├── plans/                ← implementation plans
│   ├── reports/              ← PDF плану й звіту Plan-0010 і плану дня релізу (генеруються, див. README там)
│   ├── runbooks/             ← deploy-гайди + env-template.env
│   ├── templates/            ← шаблони FRD / TD / plan / ADR
│   ├── git-workflow.md       ← branching, commits, PR
│   ├── environments.md       ← local / production, config & secrets
│   └── glossary.md           ← доменні терміни
├── scripts/
│   ├── clone-all.sh          ← клонування child repos у repos/
│   ├── pull-all.sh           ← fast-forward усіх child repos
│   ├── checkout-all.sh       ← перемикання на branch з manifest
│   ├── status-all.sh         ← branch / sync / dirty статус
│   ├── sync-env.sh           ← розподіл .env по child repos
│   ├── validate-env.sh       ← перевірка env credentials
│   ├── catalog-release.mjs   ← реліз каталогу v2 однією командою (бекап → міграція → перевірки → кеш → адмінка)
│   ├── catalog-rehearsal/    ← read-only зонди репетиції/релізу каталогу (Plan-0010 R01, D08)
│   ├── export-plan-pdf.py    ← генератор docs/reports/fillando-implementation-plan.pdf
│   ├── export-release-day-pdf.py ← генератор docs/reports/fillando-release-day.pdf (з рунбука релізу)
│   └── pdf-requirements.txt  ← залежності генератора PDF (venv)
├── tmp/                      ← [gitignored] тимчасові файли (дампи, експорти, чернетки); товари — tmp/products/
└── repos/                    ← [gitignored] child repos
    ├── fillando-be/          ← backend repo
    ├── fillando-fe/          ← frontend repo
    └── fillando-prom-mirror/ ← локальний Prom NicePrice (без remote): yarn sync:prom, yarn dev → :9101
```

---

## Documentation Hierarchy

### PDF-супровід Plan-0010

За побажанням власника (2026-10-23), при зміні Plan-0010 або його звіту M0
оновлювати також `docs/reports/fillando-implementation-plan.pdf` через
`scripts/export-plan-pdf.py`. Markdown є джерелом правди; PDF містить план і звіт
виконання. Не підтримувати статуси вручну у двох місцях. Інструкція експорту —
`docs/reports/README.md`. Початковий proposal PDF залишається історичною концепцією.
У переліку завдань підтримувати явні статуси: виконано (із межами), у роботі,
частково виконано, заплановано. Генератор відображає їх кольоровими позначками
з текстом і зведенням; змінювати статуси разом із фактичним прогресом.

Документація організована за пріоритетом (повний індекс — `docs/README.md`):

1. **`docs/requirements/FRD.md`** — єдине джерело правди щодо реалізованого функціоналу
2. **`docs/architecture/`** — domain model, state machines
3. **`docs/adr/`** — Architecture Decision Records (прийняті рішення, не переглядаються — супернудяться новими)
4. **`docs/designs/`** + **`docs/plans/`** — TD перед реалізацією, потім implementation plan
5. **`docs/runbooks/`** — інструкції з деплою, env template
6. **`docs/templates/`** — шаблони для нових FRD / TD / plan / ADR
7. **`repos/fillando-be/CLAUDE.md`** — backend-специфічні конвенції та команди
8. **`repos/fillando-fe/CLAUDE.md`** — frontend-специфічні конвенції та команди

---

## Environment Management

### Master .env

Один `.env` файл в корені мета-репо містить ВСІ змінні для обох проектів. Секції розділені маркерами:

```
# === BEGIN COMMON ===
...
# === END COMMON ===
# === BEGIN BACKEND ===
...
# === END BACKEND ===
# === BEGIN FRONTEND ===
...
# === END FRONTEND ===
```

### Sync

```bash
bash scripts/sync-env.sh
```

Скрипт розбирає `.env` по секціях і записує:
- `repos/fillando-be/.env` ← COMMON + BACKEND
- `repos/fillando-fe/.env` ← COMMON + FRONTEND

### Validate

```bash
bash scripts/validate-env.sh
```

Перевіряє наявність обов'язкових змінних та базові smoke-тести підключень.

---

## Commands

```bash
# --- Manage child repos in repos/ (all read repos.manifest) ---
bash scripts/clone-all.sh      # clone (idempotent)
bash scripts/pull-all.sh       # fast-forward all
bash scripts/checkout-all.sh   # switch all to manifest branch
bash scripts/status-all.sh     # branch / sync / dirty per repo

# --- Env ---
bash scripts/sync-env.sh       # split root .env → repos/*/.env
bash scripts/validate-env.sh   # check required vars + smoke tests

# Backend
cd repos/fillando-be
yarn start:dev              # dev server (hot reload)
yarn build                  # build
yarn lint                   # ESLint
yarn test                   # unit tests

# Frontend
cd repos/fillando-fe
yarn dev                    # dev server (port 9000)
yarn build                  # production build
```

---

## Development Workflow

### Branch Strategy

- **`main`** — production-ready, з неї йде деплой
- **`dev`** — інтеграційна гілка в child repos; щоденна робота тут
- Default-гілка на GitHub лишається `main` — базу PR треба перемикати на `dev` вручну
- Feature branches створюються від `dev` в кожному child repo окремо
- PR в `dev` через GitHub; `dev → main` мерджиться перед релізом
- Виняток: `hotfix/*` йде від `main` і мерджиться в `main` **і** `dev`
- Мета-репо лишається на одній `main` — тут лише доки й тулінг

### Commit Conventions

Кожен child repo має свої конвенції (див. їхні CLAUDE.md). Мета-репо використовує:

```
docs: update FRD with new feature
scripts: add validate-env script
chore: update env template
```

### Working with Child Repos

Claude Code агент повинен:

1. **Читати CLAUDE.md** відповідного child repo перед будь-якою роботою в ньому
2. **Перевіряти docs/requirements/FRD.md** при додаванні нового функціоналу
3. **Оновлювати FRD.md** після завершення реалізації нової фічі
4. **Не змішувати** зміни між repos — один PR = один repo

---

## Key Architecture Facts

### Backend (fillando-be)

- **API prefix:** Немає глобального prefix (`/auth/login`, не `/api/auth/login`). `/api` додається тільки Nginx на production
- **Auth:** JWT (httpOnly cookies) + Google OAuth, Argon2 + pepper
- **Roles:** `USER`, `ADMIN`
- **DB:** MongoDB через Mongoose, repository pattern
- **File storage:** AWS S3 через presigned URLs
- **Email:** Resend API
- **Delivery:** Nova Post API integration
- **Swagger:** `/swagger`

### Frontend (fillando-fe)

- **Framework:** Next.js 16 App Router, React 19
- **State:** Zustand (auth store, cart store) + React Query
- **Forms:** React Hook Form + Zod
- **HTTP:** Axios singleton з auto token refresh
- **Cart:** Dual mode — guest (localStorage) + server (API)
- **Styling:** Tailwind CSS 4, single light theme (`:root` tokens only — there is no `.dark` block and `<html>` carries no theme class)
- **UI:** Custom components (shadcn/ui conventions), Radix UI primitives
- **i18n:** Українська мова, UAH валюта

---

## Google Ads: живі дані для порад

Коли власник просить пораду про рекламу, бюджет, ROAS чи товари в Shopping — **брати цифри
напряму з акаунта Google Ads**, а не просити CSV і не гадати. Доступ лише на читання; змінити
щось в акаунті звідси неможливо.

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
- Чернетки аналізу й таблиці — у `tmp/ads/<дата>/`, не в репозиторії.

### Google Analytics 4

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

---

## Definition of Done

**Одиниця готовності — не гілка й не PR, а цільовий стан із макета власника:**
[design canvas «Оновлений каталог Fillando»](https://claude.ai/code/artifact/d6200740-5fe3-4edc-9461-b4fdf1ad08f0)
(14 екранів вітрини й адмінки). Макет складається з чотирьох джерел змін: TD-0002
(таксономія, кольори, лендінги), Фаза 0 (SEO-гігієна), TD-0006 (Google Merchant),
фікси аудиту (воронка замовлення + security).

Трекер приймання — [`docs/plans/plan-0005-catalog-target-state.md`](docs/plans/plan-0005-catalog-target-state.md).
Він, а не статус плану чи стан гілки, відповідає на питання «чи ми закінчили».

**Чотири різні стани, які не можна плутати в жодному звіті:**

| Стан | Що означає |
|---|---|
| `код у dev` | написано й змерджено в `dev`, покупець цього не бачить |
| `у проді` | `dev → main` задеплоєно, код працює на fillando.com |
| `дані готові` | міграції прогнані, контент написаний, ручні хвости розібрані |
| `видно покупцю` | усе вище разом; лише це рахується як зроблене |

**Правило формулювань.** Слова «готово», «завершено», «фінал» вживати тільки з
явною вузькою областю («PR-3 готовий», «гілка мержиться чисто») і ніколи — про
роботу загалом, доки трекер не зелений. Звіт про прогрес починати з позиції в
трекері (скільки пунктів досягнуто в проді), а не з обсягу написаного коду.

---

## Planning Entry Points

| Що | Де |
|----|----|
| Індекс усієї документації | `docs/README.md` |
| Що вже реалізовано | `docs/requirements/FRD.md` |
| Прийняті архітектурні рішення | `docs/adr/README.md` |
| Доменні терміни | `docs/glossary.md` |
| Git workflow (branching, PR) | `docs/git-workflow.md` |
| Онбординг | `CONTRIBUTING.md` |
| Як налаштувати env | `docs/runbooks/env-template.env` + `docs/environments.md` |
| Шаблони нових документів | `docs/templates/` |
| **Що вважається зробленим** | `docs/plans/plan-0005-catalog-target-state.md` |
| Живі дані Google Ads для порад | розділ «Google Ads: живі дані для порад» вище; `yarn ads:query` у `repos/fillando-be` |
| Живі дані GA4 (воронка, канали) | підрозділ «Google Analytics 4» там само; `yarn ga:query` у `repos/fillando-be` |
| Локальний Prom (розкладка асортименту, партії) | `repos/fillando-prom-mirror/CLAUDE.md` |
| Backend конвенції | `repos/fillando-be/CLAUDE.md` |
| Frontend конвенції | `repos/fillando-fe/CLAUDE.md` |
| API endpoints | `repos/fillando-be/openapi.json` |
