# prom-import — довідка

Читати, коли правиш скрипти скіла або розбираєшся, чому запис повівся дивно. Для звичайної партії
достатньо `SKILL.md`.

## Розкладка

```
tmp/                                   ← gitignored, спільна тека для будь-яких тимчасових файлів
└── products/                          ← усе про товари; інші задачі — у сусідніх теках tmp/
    ├── categories.json                ← реєстр затверджених категорій: місце в дереві, SEO, категорія Google,
    │                                     характеристики, сцена для зображення, рівень описів, вага
    ├── _category-refs/<slug>/01.jpg   ← фото-референси для зображення категорії (з фото товарів партії)
    ├── _category-images/<slug>.png    ← готове зображення плитки, яке власник згенерував і поклав сюди
    ├── _upload/                       ← images.json (кеш URL фото), <host>.json (стан вивантаження) — не видаляти
    ├── _raw/<Партія>/                 ← сирі дані: не редагувати руками
    │   ├── rows.json                  ← таблиця власника
    │   ├── table_prices.json          ← (необов'язково) ціни з таблиці
    │   ├── <prom_id>.json             ← відповідь API + характеристики зі сторінки
    │   ├── <prom_id>/01.jpg 02.jpg …  ← оригінальні фото (w1280)
    │   └── sources/<тема>/            ← скачані документи виробника (PDF, сторінки)
    └── <Партія>/                      ← результат
        ├── categories.proposed.json   ← чернетка нових категорій із характеристик Prom (сировина)
        ├── batch.json                 ← таблиця партії: категорія, варіанти, характеристики, вага — джерело правди
        ├── batch.xlsx                 ← та сама таблиця для власника (генерується з batch.json)
        ├── categories.pdf             ← пропозиція категорій перед записом
        ├── report.md                  ← що сайт має після запису (batch_release.py report)
        └── <товар>/
            ├── product.json
            ├── description.html       ← перевірений опис (див. descriptions.md)
            ├── research.md            ← джерела й розбіжності з Prom
            └── photos/01.webp …       ← товар без варіантів
                або photos/<артикул>/01.webp …  ← товар із варіантами
```

## Збір з Prom (`fetch_prom.py`)

- Prom API `GET my.prom.ua/api/v1/products/{id}` дає `name_multilang.uk`, `description_multilang.uk`, `sku`,
  `price`, `images` (порядок галереї), `presence`.
- Характеристик в API немає. Скрипт бере їх зі сторінки товару (`window.ApolloCacheState` →
  `ROOT_QUERY.product({...})` із полем `attributes`).
- Фото качаються в розмірі `_w1280_h1280_` (CDN віддає найбільший наявний).

## Формат `product.json`

```json
{
  "name": "…",
  "vendor": "NicePrice",
  "description_html": "<p>…</p>",
  "description_tier": "researched",
  "variants": [
    {
      "v_value": "63 А",
      "price": 1885,
      "stock": 0,
      "vendor_product_sku": "TOQ5-63/2",
      "prom_id": "1946573644",
      "images": ["photos/TOQ5-63_2/01.webp"],
      "source": {
        "position": "…", "prom_sku": "…", "prom_url": "…", "title": "…",
        "description_html": "…", "attributes": [], "image_urls": []
      }
    }
  ],
  "fillando": {
    "category": "avr",
    "axis": "Номінальний струм",
    "values": { "Виробник": "TOMZN", "Кількість полюсів": "2P", "Час перемикання, не більше": 8 }
  }
}
```

Відповідність `POST /products/admin/typed-drafts` (`repos/fillando-be/src/modules/product/typed-product.ts`):

| Поле JSON | API | Примітка |
|---|---|---|
| `name` | `name` | вісь дописується до назви SKU: `… — 63 А` |
| `fillando.category`, `vendor` | `category_id`, `vendor_id` | id за slug / назвою постачальника |
| `description.html` файлу | `description.html` | `description.json` — простий Quill delta з тексту |
| `fillando.values` | `attributes_v2[{k,v}]` | число — число, список — option id, кілька значень — повтор `{k,v}` |
| `fillando.axis` + `variants[].v_value` | `variant_axis {key}` + `variants[].variant_value` | число без одиниці; одиниця має збігатися з категорією |
| `variants[].price/vendor_product_sku/prom_id` | ті самі | `stock` завжди 0; ціну й залишок далі веде синхронізація Prom |
| `variants[].images` | `variants[].images` | локальні шляхи → S3 URL |
| `variants[].weight_g` | `variants[].weight_g` | грами з пакуванням; рахує `batch_table.py` |
| `description_html`, `description_tier`, `source` | — | довідка (опис Prom, рівень опису, сирі дані), у вивантаження не йдуть |

## Вхід і запис на сайт

- Логін — `tmp/.fillando-admin.env`; значення не читай і не виводь. Для проду там
  `FILLANDO_COOKIE=<заголовок Cookie з браузера, де власник увійшов в адмінку>` (адмін входить через Google,
  пароля в базі немає); для локального бекенду — `FILLANDO_EMAIL` і `FILLANDO_PASSWORD` локального акаунта.
  Скрипти самі обирають спосіб за адресою. Вхід за паролем обмежений (10 на хвилину), тому сесія локального
  бекенду зберігається в `tmp/.fillando-session.<host>.json`.
- Прод-API — `https://api.fillando.com` (не `fillando.com/api`, там 404). Перед ним Cloudflare, який відхиляє
  User-Agent `Python-urllib` (помилка 1010) — скрипти шлють власний `fillando-prom-import/1.0`.
- Назви розв'язуються в ключі `a_…` / option id `o_…` з `GET /categories/:id/admin/configuration`; скрипт
  зупиняється до першого запису, якщо щось не знайдено.
- Фото — `/upload/presign` → `PUT` у S3 (паралельно) → `/upload/confirm`, кеш URL у
  `tmp/products/_upload/images.json` (перевикористовується лише в тому самому сховищі; локальний бекенд пише
  в бакет `fillando-test`).
- Товар — `POST /products/admin/typed-drafts` з `Idempotency-Key` і глобальним `expected_revision`, строго
  послідовно; стан `tmp/products/_upload/<host>.json` + пошук за назвою в категорії — повторний запуск не дублює.
- Новий SKU до наявного товару — `PATCH /products/:id/admin/typed-draft` з `variant_action: {type: "add", …}`,
  по одному SKU, `weight_g` обов'язкова.
- Категорії: `PATCH /categories/:id/admin/details` (`{name, image, expected_revision}`, slug не змінюється),
  `PATCH /categories/:id/admin/seo` (`{expected_revision, seo}`); ревізія — `tree_page(client)[1]` у `fillando_api.py`.
- Офлайн-перевірка без сервера: `upload_fillando.py --categories-json <експорт db.categories> --dry-run`.

## Ще не зроблено

План робіт — `docs/plans/plan-0011-prom-batch-pipeline.md`. Вхід за сервісним токеном (TD-0016) замість
cookie — потребує зміни в fillando-be.
