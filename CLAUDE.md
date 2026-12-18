# CLAUDE.md — Fillando Meta Repository

Мета-репозиторій **Fillando** — інтернет-магазину (3D-друк, електрика, інструменти тощо): доки, тулінг,
скіли. Код — у child-репозиторіях у `repos/` (gitignored, кожен зі своїм remote і CLAUDE.md).

| Repo | Що | Гілка |
|------|----|-------|
| `repos/fillando-be/` | NestJS + MongoDB, API `https://api.fillando.com` | `dev` |
| `repos/fillando-fe/` | Next.js 16 вітрина й адмінка | `dev` |
| `repos/fillando-prom-mirror/` | локальна копія Prom NicePrice за деревом Fillando (`yarn dev` → :9101), не в `repos.manifest` | `main` |

Скіли: `.claude/skills/prom-import` (товари з Prom → Fillando), `.claude/skills/ads-analytics`
(живі дані Google Ads і GA4 для порад). Тимчасові файли — `tmp/` (товари — `tmp/products/`).

## Гілки й коміти

- fe/be: працюємо **прямо в `dev`** і пушимо `dev` — без feature-гілок і PR. Живе те, що в `production`
  (реліз `dev → production` робить власник). `main` не використовується. Деталі — `docs/git-workflow.md`.
- Мета-репо — одна гілка `main`, коміти `docs:` / `scripts:` / `chore:`.
- Один коміт = один repo. Перед роботою в child repo читати його CLAUDE.md.
- Новий функціонал: звіряти з `docs/requirements/FRD.md` і оновлювати його після реалізації.

## Env

Один `.env` у корені з секціями COMMON / BACKEND / FRONTEND. `bash scripts/sync-env.sh` розкладає його
в `repos/*/.env`, `bash scripts/validate-env.sh` перевіряє. Child `.env` руками не правити. Значення
ключів нікуди не виводити. Деталі — `docs/environments.md`.

## Скрипти

`scripts/clone-all.sh`, `pull-all.sh`, `checkout-all.sh`, `status-all.sh` — керування `repos/` за
`repos.manifest`. Реліз каталогу v2 і його зонди — `scripts/catalog-release.mjs`, `scripts/catalog-rehearsal/`.

При зміні Plan-0010 або його звіту M0 перегенерувати `docs/reports/fillando-implementation-plan.pdf`
(`scripts/export-plan-pdf.py`, інструкція — `docs/reports/README.md`); markdown — джерело правди, статуси
пунктів (виконано / у роботі / частково / заплановано) міняти разом із фактичним прогресом.

## Чотири стани готовності

У звітах не плутати:

| Стан | Що означає |
|---|---|
| `код у dev` | написано й запушено в `dev`, покупець цього не бачить |
| `у проді` | злито в `production` і задеплоєно, код працює на fillando.com |
| `дані готові` | міграції прогнані, контент написаний, ручні хвости розібрані |
| `видно покупцю` | усе вище разом; лише це рахується як зроблене |

Слова «готово», «завершено» — лише з вузькою областю («коміт у dev готовий»), ніколи про роботу загалом,
доки покупець цього не бачить. Трекер макета каталогу — `docs/plans/plan-0005-catalog-target-state.md`.

## Де що

| Що | Де |
|----|----|
| Індекс документації | `docs/README.md` |
| Що реалізовано | `docs/requirements/FRD.md` |
| ADR, TD, плани, рунбуки, шаблони | `docs/adr/`, `docs/designs/`, `docs/plans/`, `docs/runbooks/`, `docs/templates/` |
| Доменні терміни | `docs/glossary.md` |
| API endpoints | `repos/fillando-be/openapi.json` |
