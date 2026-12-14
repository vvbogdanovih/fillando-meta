"""The batch table: one place where a batch's categories, variants, characteristics and weights are decided.

    python3 -I batch_table.py init   <raw_dir> <batch_dir>     # rows from the Prom data → batch.json
    python3 -I batch_table.py check  <batch_dir>               # rules below; exit 1 on errors
    <venv>/bin/python -I batch_table.py export <batch_dir>     # batch.json → batch.xlsx for the owner
    <venv>/bin/python -I batch_table.py import <batch_dir>     # the owner's edits and answers → batch.json
    python3 -I batch_table.py apply  <batch_dir>               # → `fillando` block and weight_g in product.json

`batch.json` is the source of truth, `batch.xlsx` is how the owner reads and edits it (openpyxl:
`python3 -m venv tmp/.venv-prom-import && tmp/.venv-prom-import/bin/pip install openpyxl`).
Categories and their characteristics come from the registry tmp/products/categories.json (apply_categories.py).

A row is one SKU:

    {"n": 1, "prom_id": "2423441111", "sku": "JK-B2A8S", "name": "…", "price": 2145, "photos": 10,
     "category": "aktyvni-balansyry",        # slug from the registry; null until decided
     "product": "JK-B2A8S",                  # folder = product; SKUs of one product share it
     "axis": null, "axis_value": null,       # the characteristic that tells the product's SKUs apart, and its value
     "tier": null,                           # researched | quick; null = the category's default
     "net_weight_g": 450, "net_weight_source": "[M] специфікація, §4.1",
     "weight_g": null,                       # set only to override net + packaging / the category default
     "values": {"Струм балансування": {"value": 2, "source": "[M] специфікація, §4.1", "quote": "2 A"}},
     "candidates": {"Виробник": "Jikong"},   # what Prom says — reference only, never a value by itself
     "questions": [{"field": "Інтерфейси", "text": "…", "proposal": "…"}]}

A row may add a SKU to a product that is already on the site instead of making a new one:

    {"existing_product": "69c3a587055a17e4326891dc", "axis": "Колір", "axis_value": "Фіолетовий", "values": {}, …}

Such a product keeps its own name, description and characteristics: its rows carry no `values`, need no
description and no `product_name`; only the axis value, the weight and the photos are the batch's.
Rows the owner decided not to take (the same article already on the site under another Prom card, a duplicate
inside the batch) move to `batch["skipped"]`: [{"n", "prom_id", "sku", "name", "reason"}]; `init` does not
bring them back.

Rules `check` enforces:
- a value needs a source that starts with [M] (manufacturer's document), [F] (photo of the product), [E]
  (model-independent engineering fact) or «власник»; a seller's text ([S]) is never a source;
- a value fits its characteristic: number, true/false, a list option, several values only where allowed;
- SKUs of one product share the category, the axis and every other value, and differ in the axis value.
Missing required values, missing weight and list options that do not exist yet are questions for the owner.
"""
import datetime, glob, json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # `-I` leaves the script folder off sys.path
from fillando_api import REGISTRY, ROOT

SOURCE = re.compile(r'^(\[(M|F|E)\]|власник)')
TIER_LABEL = {'researched': 'досліджений', 'quick': 'швидкий'}
TIER_KEY = {v: k for k, v in TIER_LABEL.items()}
BOOL_LABEL = {True: 'так', False: 'ні'}
FIXED = ['№', 'Prom ID', 'Артикул', 'Назва на Prom', 'Товар', 'Вісь варіантів', 'Значення осі', 'Рівень опису',
         'Вага нетто, г', 'Вага з пакуванням, г']


def load(batch_dir):
    path = os.path.join(batch_dir, 'batch.json')
    if not os.path.exists(path):
        sys.exit(f'Немає {path}: спершу init')
    return json.load(open(path, encoding='utf-8'))


def save(batch_dir, batch):
    with open(os.path.join(batch_dir, 'batch.json'), 'w', encoding='utf-8') as fh:
        json.dump(batch, fh, ensure_ascii=False, indent=1)
        fh.write('\n')


def registry():
    if not os.path.exists(REGISTRY):
        sys.exit(f'Немає {REGISTRY}: спершу apply_categories.py export')
    return {c['slug']: c for c in json.load(open(REGISTRY, encoding='utf-8'))['categories']}


def folder(sku):
    return sku.replace('/', '_').replace(' ', '_')


def xlsx_sha(path):
    import hashlib
    return hashlib.sha256(open(path, 'rb').read()).hexdigest() if os.path.exists(path) else None


def guard_xlsx(batch_dir, batch):
    """batch.xlsx is the owner's working copy: never overwrite edits that `import` has not read.

    export records the file's hash, import records the hash of the file it read. A file that differs from the
    recorded hash holds the owner's unread edits: export stops. Every overwrite keeps a timestamped copy."""
    path = os.path.join(batch_dir, 'batch.xlsx')
    sha = xlsx_sha(path)
    if sha is None:
        return
    backup = os.path.join(batch_dir, f'batch.{datetime.datetime.now():%Y%m%d-%H%M%S}.xlsx.bak')
    import shutil
    shutil.copy2(path, backup)
    if sha != batch.get('xlsx_sha256'):
        sys.exit(f'batch.xlsx змінено після останнього export (відповіді власника?): спершу `import`. Копія: {backup}')


# ---------- init ----------

MIRROR = os.path.join(ROOT, 'repos', 'fillando-prom-mirror', 'data')


def mirror_hints():
    """Prom ID → tree node of the local Prom mirror (repos/fillando-prom-mirror), if it is cloned."""
    try:
        nodes = {n['id']: n for n in json.load(open(os.path.join(MIRROR, 'taxonomy.json'), encoding='utf-8'))['nodes']}
        assignments = json.load(open(os.path.join(MIRROR, 'assignments.json'), encoding='utf-8'))
    except FileNotFoundError:
        return {}
    return {pid: nodes[a['node']] for pid, a in assignments.items() if a['node'] in nodes}


def mirror_skips():
    """Prom ID → the owner's «не виставляти» mark in the local Prom mirror ({note?, at}), if it is cloned."""
    try:
        return json.load(open(os.path.join(MIRROR, 'skips.json'), encoding='utf-8'))
    except FileNotFoundError:
        return {}


def init(raw_dir, batch_dir):
    os.makedirs(batch_dir, exist_ok=True)
    path = os.path.join(batch_dir, 'batch.json')
    batch = json.load(open(path, encoding='utf-8')) if os.path.exists(path) else \
        {'batch': os.path.basename(os.path.abspath(batch_dir)), 'rows': []}
    known = {r['prom_id'] for r in batch['rows']} | {str(r['prom_id']) for r in batch.get('skipped') or []}
    recs = sorted((json.load(open(p, encoding='utf-8')) for p in glob.glob(os.path.join(glob.escape(raw_dir), '*.json'))
                   if re.fullmatch(r'\d+\.json', os.path.basename(p))), key=lambda r: r['n'])
    prices_path = os.path.join(raw_dir, 'table_prices.json')
    table_prices = json.load(open(prices_path, encoding='utf-8')) if os.path.exists(prices_path) else {}
    hints = mirror_hints()
    skips = mirror_skips()
    added = 0
    # a Prom ID that returned nothing must not vanish from the batch: it becomes an error the owner sees
    batch['missing'] = [{'n': r['n'], 'prom_id': r['prom_id'], 'sku': r.get('expected_sku'), 'name': r.get('position')}
                        for r in recs if r.get('status') in ('not_found', 'fetch_failed')]
    for r in recs:
        if r['prom_id'] in known or r.get('status') in ('not_found', 'fetch_failed'):
            continue
        batch['rows'].append({
            'n': r['n'], 'prom_id': r['prom_id'], 'sku': r['sku'], 'name': r['name_uk'], 'price': r['price'],
            'table_sku': r.get('expected_sku'), 'table_name': r.get('position'), 'table_price': table_prices.get(r['prom_id']),
            'photos': len(r.get('jpeg_files') or []), 'prom_category': (r.get('prom_category') or {}).get('caption'),
            'category': None, 'product': folder(r['sku']), 'axis': None, 'axis_value': None, 'tier': None,
            'net_weight_g': None, 'net_weight_source': None, 'weight_g': None, 'values': {},
            'candidates': {a['name']: a['value'] for a in r.get('attributes') or [] if a.get('value')},
            'questions': []})
        node = hints.get(str(r['prom_id']))
        if node and node.get('fillando_slug'):
            batch['rows'][-1]['category'] = node['fillando_slug']
        elif node:
            batch['rows'][-1]['questions'].append({
                'field': 'Категорія', 'proposal': node['name'],
                'text': f'Локальний Prom кладе товар у «{node["name"]}»: на Fillando такої категорії ще немає'})
        skip = skips.get(str(r['prom_id']))
        if skip is not None:  # marked in the mirror; the owner may have changed their mind, so ask
            batch['rows'][-1]['questions'].append({
                'field': 'Рішення', 'kind': 'owner', 'proposal': 'прибрати з партії',
                'text': 'У локальному Prom товар позначено «не виставляти»'
                        + (f': {skip["note"]}' if skip.get('note') else '')})
        added += 1
    batch['rows'].sort(key=lambda r: r['n'])
    save(batch_dir, batch)
    print(f'{added} нових рядків, усього {len(batch["rows"])} → {path}')
    for m in batch['missing']:
        print(f'  НЕ ЗНАЙДЕНО на Prom: №{m["n"]} {m["sku"]} (Prom ID {m["prom_id"]})')


# ---------- rules ----------

def value_error(char, value):
    """None when `value` fits the characteristic, else what is wrong."""
    values = value if isinstance(value, list) else [value]
    if isinstance(value, list) and not char.get('multiple'):
        return 'приймає одне значення'
    if not values:
        return 'порожній список'
    for v in values:
        t = char['type']
        if t == 'number' and (isinstance(v, bool) or not isinstance(v, (int, float))):
            return f'потрібне число, а не {v!r}'
        if t == 'boolean' and not isinstance(v, bool):
            return f'потрібно так/ні, а не {v!r}'
        if t in ('string', 'enum') and (not isinstance(v, str) or not v.strip()):
            return f'потрібен непорожній текст, а не {v!r}'
    return None


def can_be_axis(char):
    return bool(char.get('required')) and not char.get('multiple') and (
        char['type'] in ('number', 'enum', 'boolean') or char.get('semantic') == 'color')


def weight(row, cat):
    """→ (grams | None, how it was obtained)."""
    pipe = (cat or {}).get('pipeline') or {}
    if row.get('weight_g'):
        return row['weight_g'], 'задано для SKU'
    if row.get('net_weight_g'):
        if pipe.get('packaging_g') is None:
            return None, 'є вага нетто, але для категорії не задано надбавку на пакування'
        return row['net_weight_g'] + pipe['packaging_g'], \
            f'нетто {row["net_weight_g"]} г ({row.get("net_weight_source") or "джерело не вказано"}) + пакування {pipe["packaging_g"]} г'
    if pipe.get('default_weight_g'):
        return pipe['default_weight_g'], 'типова вага категорії'
    return None, 'немає ні ваги нетто, ні типової ваги категорії'


def tier(row, cat):
    return row.get('tier') or ((cat or {}).get('pipeline') or {}).get('description_tier')


def shown(row):
    """How a row is called in messages: its article, or the Prom ID while it has none."""
    return row.get('sku') or f'Prom {row["prom_id"]}'


def same_sku(a, b):
    norm = lambda v: re.sub(r'\s+', '', str(v or '')).casefold()
    return norm(a) == norm(b)


def review(batch, cats):
    """→ list of {row, field, kind: error|question|note, text, proposal}. `field` is a column title or None."""
    out = []
    add = lambda row, field, kind, text, proposal='': out.append(
        {'row': row, 'field': field, 'kind': kind, 'text': text, 'proposal': proposal})
    products, no_tier = {}, set()
    for m in batch.get('missing') or []:
        add(dict(m, category=None), 'Prom ID', 'error',
            f'За Prom ID {m["prom_id"]} товару на Prom немає («{m.get("name") or ""}»): позицію не взято в партію')
    for m in batch.get('skipped') or []:
        add(dict(m, category=None), None, 'note', f'Пропущено за рішенням власника: {m["reason"]}')
    for row in batch['rows']:
        products.setdefault(row['product'], []).append(row)
        cat = cats.get(row['category']) if row.get('category') else None
        extends = bool(row.get('existing_product'))
        if not row.get('sku'):
            add(row, 'Артикул', 'error', f'На Prom у позиції {row["prom_id"]} («{row["name"]}») порожній артикул, '
                'а для Fillando він обов’язковий: задайте артикул на Prom і стягніть позицію ще раз')
        if row.get('table_sku') and same_sku(row['table_sku'], row['sku']):
            if row['table_sku'] != row['sku']:
                add(row, 'Артикул', 'note', f'Артикул у списку — «{row["table_sku"]}», на Prom — «{row["sku"]}»: різниться лише написання, беремо з Prom')
        elif row.get('table_sku') and not row.get('sku_confirmed'):
            # a different article usually means a wrong Prom ID, i.e. a different product: never pass silently
            add(row, 'Артикул', 'question',
                f'Артикул не збігається: у списку «{row["table_sku"]}» ({row.get("table_name") or "без назви"}), '
                f'за цим Prom ID — «{row["sku"]}» ({row["name"]}). Це той товар?',
                'так — беремо товар із Prom; ні — дайте правильний Prom ID')
        if row.get('table_price') and row['table_price'] != row.get('price'):
            add(row, None, 'note', f'Ціна у списку власника — {row["table_price"]}, на Prom — {row.get("price")} (беремо з Prom)')
        if not row.get('category'):
            add(row, None, 'question', 'Не визначено категорію',
                f'на Prom: {row["prom_category"]}' if row.get('prom_category') else '')
            continue
        if not cat:
            add(row, None, 'error', f'Категорії «{row["category"]}» немає в реєстрі категорій')
            continue
        if cat['kind'] != 'product':
            add(row, None, 'error', f'«{row["category"]}» — група, товари в неї не кладуть')
            continue
        chars = {c['label']: c for c in cat.get('characteristics', [])}
        axis = row.get('axis')
        if axis:
            if axis not in chars:
                add(row, 'Вісь варіантів', 'error', f'Осі «{axis}» немає серед характеристик категорії')
            elif not can_be_axis(chars[axis]):
                add(row, 'Вісь варіантів', 'error',
                    f'«{axis}» не може бути віссю: потрібна обов’язкова характеристика з одним значенням (число, список, так/ні або колір)')
            else:
                problem = 'не задано' if row.get('axis_value') is None else value_error(chars[axis], row['axis_value'])
                if problem:
                    add(row, 'Значення осі', 'error', f'Значення осі «{axis}»: {problem}')
                elif chars[axis]['type'] == 'enum' and row['axis_value'] not in chars[axis].get('options', []):
                    add(row, 'Значення осі', 'question',
                        f'У списку «{axis}» немає варіанта «{row["axis_value"]}»', 'додати варіант у категорію')
            if axis in row['values']:
                add(row, axis, 'error', f'«{axis}» — вісь, її значення задає стовпець «Значення осі»')
        if extends:
            if not re.fullmatch(r'[a-f0-9]{24}', str(row['existing_product'])):
                add(row, 'Товар', 'error', f'existing_product «{row["existing_product"]}» — не id товару')
            if not axis:
                add(row, 'Вісь варіантів', 'error', 'SKU до наявного товару додається лише по його осі варіантів')
            if row['values']:
                add(row, None, 'error', 'Характеристики наявного товару партія не змінює: values має бути порожнім')
        for label, cell in row['values'].items():
            char = chars.get(label)
            if not char:
                add(row, None, 'error', f'Характеристики «{label}» немає в категорії «{row["category"]}»')
                continue
            if char.get('semantic') == 'color':  # the shop refuses it: COLOR_VALUE_ON_SKU
                add(row, label, 'error', f'«{label}» — колір: на сайті він буває лише віссю варіантів '
                                         f'(колір зі словника на SKU), значенням товару його не записати')
                continue
            problem = value_error(char, cell.get('value'))
            if problem:
                add(row, label, 'error', f'«{label}»: {problem}')
                continue
            if not SOURCE.match(cell.get('source') or ''):
                add(row, label, 'error',
                    f'«{label}»: джерело має починатися з [M], [F], [E] або «власник» (зараз: {cell.get("source")!r})')
            if char['type'] == 'enum':
                given = cell['value'] if isinstance(cell['value'], list) else [cell['value']]
                new = [v for v in given if v not in char.get('options', [])]
                if new:
                    add(row, label, 'question', f'У списку «{label}» немає варіанта: {", ".join(new)}',
                        'додати варіант у категорію')
        for label, char in chars.items():
            asked = any(q.get('field') == label for q in row.get('questions') or [])  # already asked in words
            if char.get('required') and label != axis and label not in row['values'] and not asked and not extends:
                hint = row.get('candidates', {}).get(label)
                add(row, label, 'question', f'Обов’язкова «{label}» без підтвердженого значення',
                    f'на Prom: {hint} (не перевірено)' if hint else '')
        grams, how = weight(row, cat)
        if grams is None:
            add(row, 'Вага з пакуванням, г', 'question', f'Немає ваги: {how}')
        elif how == 'типова вага категорії':
            add(row, 'Вага з пакуванням, г', 'note', f'Вага {grams} г — типова для категорії')
        if not extends and tier(row, cat) not in TIER_LABEL and row['category'] not in no_tier:
            no_tier.add(row['category'])  # asked once per category, not per SKU
            add(row, 'Рівень опису', 'question', f'Для категорії «{cat["name"]}» не задано рівень описів',
                'досліджений або швидкий')
        for q in row.get('questions') or []:
            add(row, q.get('field'), 'question', q['text'], q.get('proposal', ''))
    for name, rows in products.items():
        first = rows[0]
        if len(rows) == 1:
            # the colour is the SKU's colour even on a product with one SKU (the shop's rule)
            axis_char = next((c for c in (cats.get(first.get("category")) or {}).get("characteristics", [])
                              if c['label'] == first.get('axis')), {})
            if first.get('axis') and axis_char.get('semantic') != 'color':
                add(first, 'Вісь варіантів', 'error', 'Вісь задано, але в товарі один SKU')
            continue
        if len({r.get('category') for r in rows}) > 1:
            add(first, 'Товар', 'error', f'SKU товару «{name}» лежать у різних категоріях')
            continue
        if len({r.get('existing_product') for r in rows}) > 1:
            add(first, 'Товар', 'error', f'SKU товару «{name}» мають різний existing_product')
            continue
        if len({r.get('axis') for r in rows}) > 1 or not first.get('axis'):
            add(first, 'Вісь варіантів', 'error', f'У товарі «{name}» {len(rows)} SKU: усім потрібна одна вісь варіантів')
            continue
        if len({json.dumps(r.get('axis_value'), ensure_ascii=False) for r in rows}) != len(rows):
            add(first, 'Значення осі', 'error', f'У товарі «{name}» повторюються значення осі')
        plain = lambda r: {k: v.get('value') for k, v in r['values'].items()}
        for r in rows[1:]:
            diff = sorted(k for k in set(plain(first)) | set(plain(r)) if plain(first).get(k) != plain(r).get(k))
            if diff:
                add(r, diff[0], 'error',
                    f'Характеристики спільні для товару «{name}», а в SKU {r["sku"]} відрізняються: {", ".join(diff)}')
    return out


def check(batch_dir):
    batch, cats = load(batch_dir), registry()
    issues = review(batch, cats)
    for kind, title in (('error', 'Помилки'), ('question', 'Питання власнику'), ('note', 'Примітки')):
        some = [i for i in issues if i['kind'] == kind]
        if some:
            print(f'{title} ({len(some)}):')
            for i in some:
                print(f'  {shown(i["row"])}: {i["text"]}' + (f' — {i["proposal"]}' if i['proposal'] else ''))
    rows = batch['rows']
    print(f'{len(rows)} SKU, {len({r["product"] for r in rows})} товарів, '
          f'{len({r["category"] for r in rows if r.get("category")})} категорій')
    if any(i['kind'] == 'error' for i in issues):
        sys.exit(1)


# ---------- xlsx ----------

def header(char):
    return char['label'] + (f', {char["unit"]}' if char.get('unit') else '') + (' *' if char.get('required') else '')


def encode(value):
    if isinstance(value, list):
        return '; '.join(encode(v) for v in value)
    if isinstance(value, bool):
        return BOOL_LABEL[value]
    return value


def decode(char, cell):
    """A cell → a typed value, None for empty; raises ValueError on what cannot be read."""
    if cell is None or (isinstance(cell, str) and not cell.strip()):
        return None
    parts = [p.strip() for p in str(cell).split(';')] if char.get('multiple') else [cell]
    out = []
    for p in parts:
        if char['type'] == 'number':
            if isinstance(p, bool) or not isinstance(p, (int, float)):
                try:
                    p = float(str(p).replace(',', '.').replace(' ', ''))
                except ValueError:
                    raise ValueError(f'«{char["label"]}»: «{p}» не число')
            p = int(p) if float(p).is_integer() else float(p)
        elif char['type'] == 'boolean':
            key = str(p).strip().lower()
            if key not in ('так', 'ні'):
                raise ValueError(f'«{char["label"]}»: потрібно «так» або «ні», а не «{p}»')
            p = key == 'так'
        else:
            p = str(p).strip()
        out.append(p)
    return out if char.get('multiple') else out[0]


def sheet_title(text, used):
    title = re.sub(r'[\[\]:*?/\\]', ' ', text)[:31].strip() or 'Категорія'
    base, n = title, 2
    while title in used:
        title = f'{base[:28]} {n}'
        n += 1
    used.add(title)
    return title


def export(batch_dir):
    from openpyxl import Workbook
    from openpyxl.comments import Comment
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    batch, cats = load(batch_dir), registry()
    guard_xlsx(batch_dir, batch)
    issues = review(batch, cats)
    fill = {'error': PatternFill('solid', fgColor='F8C9C4'), 'question': PatternFill('solid', fgColor='FFF2B3'),
            'note': PatternFill('solid', fgColor='E6E9ED'), 'head': PatternFill('solid', fgColor='153D35')}
    wrap = Alignment(wrap_text=True, vertical='top')
    wb = Workbook()

    def head(ws, titles, widths):
        ws.append(titles)
        for i, w in enumerate(widths, 1):
            c = ws.cell(1, i)
            c.font, c.fill, c.alignment = Font(bold=True, color='FFFFFF'), fill['head'], wrap
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = 'A2'

    # 1. questions: the only sheet the owner has to fill in
    ws = wb.active
    ws.title = 'Питання'
    head(ws, ['№', 'Артикул', 'Категорія', 'Тип', 'Питання', 'Пропозиція / довідка', 'Ваша відповідь'],
         [5, 22, 26, 11, 60, 40, 40])
    # one line per question, so an article repeats: its repeats are greyed and a rule separates the articles
    # (the cells stay filled — `import` reads the article from every line)
    from openpyxl.styles import Border, Font, Side
    ask, last = [i for i in issues if i['kind'] != 'note'], None
    for i in sorted(ask, key=lambda i: (i['row']['n'], i['kind'] != 'error')):
        cat = cats.get(i['row'].get('category') or '')
        ws.append([i['row']['n'], shown(i['row']), cat['name'] if cat else (i['row'].get('category') or '—'),
                   'помилка' if i['kind'] == 'error' else 'питання', i['text'], i['proposal'], None])
        first, last = i['row']['prom_id'] != last, i['row']['prom_id']
        for c in ws[ws.max_row]:
            if first:
                c.border = Border(top=Side(style='medium', color='1F3B2F'))
            elif c.column <= 3:
                c.font = Font(color='B0B0B0')
            c.alignment = wrap
        ws.cell(ws.max_row, 4).fill = fill[i['kind']]
    if not ask:
        ws.append([None, None, None, None, 'Питань немає: таблицю можна просто переглянути.', None, None])

    # 2. one sheet per category
    used = {'Питання', 'Категорії', 'Без категорії'}
    by_cat = {}
    for row in batch['rows']:
        by_cat.setdefault(row['category'] if row.get('category') in cats else None, []).append(row)
    sheets = {}
    for slug in sorted(by_cat, key=lambda s: (s is None, cats[s]['name'] if s else '')):
        cat = cats.get(slug) if slug else None
        chars = cat.get('characteristics', []) if cat else []
        title = sheet_title(cat['name'], used) if cat else 'Без категорії'
        sheets[title] = slug
        ws = wb.create_sheet(title)
        head(ws, FIXED + [header(c) for c in chars], [5, 13, 20, 46, 20, 20, 13, 14, 13, 15] + [20] * len(chars))
        for j, c in enumerate(chars, len(FIXED) + 1):
            kind = {'string': 'текст', 'number': 'число', 'boolean': 'так / ні', 'enum': 'список'}[c['type']]
            note = kind + ('; кілька значень через «;»' if c.get('multiple') else '') + \
                ('\n' + ', '.join(c['options']) if c.get('options') else '') + \
                ('\nобов’язкова' if c.get('required') else '')
            ws.cell(1, j).comment = Comment(note, 'prom-import', width=260, height=110)
        marks = {}
        for i in issues:
            if i['row'].get('category') == slug or (slug is None and i['row'].get('category') not in cats):
                marks.setdefault((i['row']['prom_id'], i['field']), []).append(i)
        columns = {t: n for n, t in enumerate(FIXED + [c['label'] for c in chars], 1)}
        for row in by_cat[slug]:
            grams, how = weight(row, cat)
            line = [row['n'], row['prom_id'], row['sku'], row['name'], row['product'], row.get('axis'),
                    encode(row.get('axis_value')), TIER_LABEL.get(tier(row, cat)), row.get('net_weight_g'), grams]
            line += [encode(row['values'][c['label']]['value']) if c['label'] in row['values'] else None for c in chars]
            ws.append(line)
            r = ws.max_row
            for c in ws[r]:
                c.alignment = wrap
            for c in chars:
                cell = row['values'].get(c['label'])
                if cell:
                    text = cell.get('source', '') + (f'\n«{cell["quote"]}»' if cell.get('quote') else '')
                    ws.cell(r, columns[c['label']]).comment = Comment(text[:1500], 'prom-import', width=300, height=120)
                elif c['label'] in row.get('candidates', {}) and c['label'] != row.get('axis'):
                    ws.cell(r, columns[c['label']]).comment = Comment(
                        f'На Prom: {row["candidates"][c["label"]]}\n(не перевірено, тому не заповнено)', 'prom-import',
                        width=300, height=80)
            ws.cell(r, columns['Вага з пакуванням, г']).comment = Comment(how, 'prom-import', width=300, height=80)
            for (pid, field), found in marks.items():
                if pid != row['prom_id']:
                    continue
                worst = 'error' if any(i['kind'] == 'error' for i in found) else \
                    'question' if any(i['kind'] == 'question' for i in found) else 'note'
                ws.cell(r, columns.get(field, columns['Артикул'])).fill = fill[worst]
        last = ws.max_row + 200
        for c in chars:
            col = get_column_letter(columns[c['label']])
            options = BOOL_LABEL.values() if c['type'] == 'boolean' else \
                c.get('options', []) if c['type'] == 'enum' and not c.get('multiple') else None
            formula = '"' + ','.join(options) + '"' if options else None
            if formula and len(formula) <= 255 and not any(',' in o for o in options):
                dv = DataValidation(type='list', formula1=formula, allow_blank=True, showErrorMessage=False)
                ws.add_data_validation(dv)
                dv.add(f'{col}2:{col}{last}')
        dv = DataValidation(type='list', formula1='"' + ','.join(TIER_LABEL.values()) + '"', allow_blank=True)
        ws.add_data_validation(dv)
        dv.add(f'H2:H{last}')

    # 3. the categories of this batch
    ws = wb.create_sheet('Категорії')
    head(ws, ['Категорія', 'Адреса (slug)', 'У групі', 'SKU в партії', 'Рівень описів', 'Пакування, г',
              'Типова вага, г', 'Характеристики (* — обов’язкова)'], [34, 24, 26, 10, 14, 12, 13, 90])
    for slug in sorted((s for s in by_cat if s), key=lambda s: cats[s]['name']):
        cat, pipe = cats[slug], cats[slug].get('pipeline') or {}
        ws.append([cat['name'], slug, cats[cat['parent']]['name'] if cat.get('parent') in cats else cat.get('parent'),
                   len(by_cat[slug]), TIER_LABEL.get(pipe.get('description_tier')), pipe.get('packaging_g'),
                   pipe.get('default_weight_g'), '; '.join(header(c) for c in cat.get('characteristics', []))])
        for c in ws[ws.max_row]:
            c.alignment = wrap

    batch['sheets'] = sheets
    save(batch_dir, batch)
    path = os.path.join(batch_dir, 'batch.xlsx')
    wb.save(path)
    batch['xlsx_sha256'] = xlsx_sha(path)
    save(batch_dir, batch)
    count = lambda k: sum(1 for i in issues if i['kind'] == k)
    print(f'{path}: {len(batch["rows"])} SKU, помилок {count("error")}, питань {count("question")}, приміток {count("note")}')


def import_(batch_dir):
    from openpyxl import load_workbook

    batch, cats = load(batch_dir), registry()
    path = os.path.join(batch_dir, 'batch.xlsx')
    wb = load_workbook(path, data_only=True)
    batch['xlsx_sha256'] = xlsx_sha(path)  # this file's edits are read now: export may replace it
    rows = {r['prom_id']: r for r in batch['rows']}
    stamp = f'власник, таблиця {datetime.date.today().isoformat()}'
    changes, problems = [], []
    for title, slug in (batch.get('sheets') or {}).items():
        if title not in wb.sheetnames:
            problems.append(f'немає аркуша «{title}»')
            continue
        ws = wb[title]
        cat = cats.get(slug) if slug else None
        chars = {header(c): c for c in (cat.get('characteristics', []) if cat else [])}
        titles = [c.value for c in ws[1]]
        for line in ws.iter_rows(min_row=2, values_only=True):
            cells = dict(zip(titles, line))
            pid = str(cells.get('Prom ID') or '').strip()
            if not pid:
                continue
            row = rows.get(pid)
            if not row:
                problems.append(f'{title}: Prom ID {pid} немає в партії')
                continue
            note = lambda what, old, new, row=row: changes.append(f'{row["sku"]}: {what}: {old!r} → {new!r}')
            text = lambda v: (str(v).strip() or None) if v is not None else None
            for field, key in (('Товар', 'product'), ('Вісь варіантів', 'axis')):
                new = text(cells.get(field))
                if new != row.get(key) and not (key == 'product' and new is None):
                    note(field, row.get(key), new)
                    row[key] = new
            new = TIER_KEY.get(text(cells.get('Рівень опису')) or '')
            if new and new != tier(row, cat):
                note('Рівень опису', TIER_LABEL.get(tier(row, cat)), TIER_LABEL[new])
                row['tier'] = new
            try:
                axis_char = next((c for c in chars.values() if c['label'] == row.get('axis')), None)
                new = decode(axis_char, cells.get('Значення осі')) if axis_char else text(cells.get('Значення осі'))
                if new != row.get('axis_value') and not (new is None and not row.get('axis')):
                    note('Значення осі', row.get('axis_value'), new)
                    row['axis_value'] = new
                number = {'label': 'вага', 'type': 'number'}
                new = decode(number, cells.get('Вага нетто, г'))
                if new != row.get('net_weight_g'):
                    note('Вага нетто', row.get('net_weight_g'), new)
                    row['net_weight_g'], row['net_weight_source'] = new, stamp if new else None
                new = decode(number, cells.get('Вага з пакуванням, г'))
                if new != weight(row, cat)[0]:
                    note('Вага з пакуванням', weight(row, cat)[0], new)
                    row['weight_g'] = new
                for title_, char in chars.items():
                    new = decode(char, cells.get(title_))
                    old = (row['values'].get(char['label']) or {}).get('value')
                    if new == old:
                        continue
                    note(char['label'], old, new)
                    if new is None:
                        row['values'].pop(char['label'], None)
                    else:
                        row['values'][char['label']] = {'value': new, 'source': stamp}
            except ValueError as e:
                problems.append(f'{row["sku"]}: {e}')
    answers = []
    if 'Питання' in wb.sheetnames:
        for line in wb['Питання'].iter_rows(min_row=2, values_only=True):
            if len(line) >= 7 and line[6] not in (None, ''):
                answers.append({'sku': line[1], 'question': line[4], 'answer': str(line[6]).strip()})
    if answers:
        batch['answers'] = (batch.get('answers') or []) + [a for a in answers if a not in (batch.get('answers') or [])]
    save(batch_dir, batch)
    print(f'Змін у клітинках: {len(changes)}')
    for c in changes:
        print('  ' + c)
    print(f'Відповідей на питання: {len(answers)}')
    for a in answers:
        print(f'  {a["sku"]}: {a["question"]} → {a["answer"]}')
    if problems:
        sys.exit('Не прочитано:\n  ' + '\n  '.join(problems))


# ---------- apply ----------

def apply(batch_dir):
    batch, cats = load(batch_dir), registry()
    if any(i['kind'] == 'error' for i in review(batch, cats)):
        sys.exit('У таблиці є помилки (check): product.json не змінено')
    products = {}
    for row in batch['rows']:
        products.setdefault(row['product'], []).append(row)
    done = skipped = 0
    for name, rows in sorted(products.items()):
        path = os.path.join(batch_dir, name, 'product.json')
        if not rows[0].get('category'):
            print(f'· {name}: без категорії, пропущено')
            skipped += 1
            continue
        if not os.path.exists(path):
            print(f'· {name}: немає product.json (товар ще не зібрано), пропущено')
            skipped += 1
            continue
        product = json.load(open(path, encoding='utf-8'))
        by_prom = {str(v['prom_id']): v for v in product['variants']}
        if set(by_prom) != {r['prom_id'] for r in rows}:
            sys.exit(f'{name}: SKU в product.json і в таблиці не збігаються')
        cat = cats[rows[0]['category']]
        product['fillando'] = {'category': rows[0]['category'], 'axis': rows[0].get('axis'),
                               'values': {k: v['value'] for k, v in rows[0]['values'].items()}}
        if rows[0].get('existing_product'):  # SKUs added to a product on the site: its description stays
            product['fillando']['existing_product'] = rows[0]['existing_product']
            product['description_tier'] = None
        else:
            product['description_tier'] = tier(rows[0], cat)
        for row in rows:
            variant = by_prom[row['prom_id']]
            if row.get('axis'):
                variant['v_value'] = row['axis_value']
            grams, _ = weight(row, cat)
            if grams:
                variant['weight_g'] = grams
            else:
                variant.pop('weight_g', None)
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump(product, fh, ensure_ascii=False, indent=2)
            fh.write('\n')
        done += 1
    print(f'Оновлено {done} product.json, пропущено {skipped}')


if __name__ == '__main__':
    commands = {'init': (init, 2), 'check': (check, 1), 'export': (export, 1), 'import': (import_, 1), 'apply': (apply, 1)}
    if len(sys.argv) < 2 or sys.argv[1] not in commands or len(sys.argv) != 2 + commands[sys.argv[1]][1]:
        sys.exit(__doc__.split('\n\nA row')[0])
    commands[sys.argv[1]][0](*[os.path.abspath(p) for p in sys.argv[2:]])
