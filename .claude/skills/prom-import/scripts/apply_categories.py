"""Categories from a file instead of the admin UI: place in the tree, characteristics, SEO copy, Google
category and the tile image.

    python3 -I apply_categories.py plan   [file] --base https://api.fillando.com      # read-only comparison
    python3 -I apply_categories.py plan   [file] --categories-json cats.json          # the same, offline
    python3 -I apply_categories.py apply  [file] --base http://localhost:9001 [--extend] [--allow-incomplete]
    python3 -I apply_categories.py export [file] --base … | --categories-json … [slug …]

`file` defaults to tmp/products/categories.json — the registry of approved categories:

    {"categories": [
      {"slug": "avr", "name": "Автомати введення резерву (АВР)", "kind": "product", "parent": "shchytove-obladnannia",
       "seo": {"title": "…", "description": "…", "h1": "…", "intro_html": null, "bottom_html": null},
       "google": {"id": 499932, "path": "Hardware > Power & Electrical Supplies > …"},
       "image": {"scene": "The transfer switch from the photo alone, turned about 30 degrees …"},
                                        # "collage": true — several products of the category, one photo per product
       "pipeline": {"description_tier": "researched", "packaging_g": 50, "default_weight_g": 300},
       "characteristics": [
         {"label": "Виробник", "type": "string", "required": true, "filter": true, "semantic": "brand"},
         {"label": "Номінальний струм", "type": "number", "unit": "А", "required": true, "filter": true},
         {"label": "Кількість полюсів", "type": "enum", "options": ["2P", "4P"], "required": true, "filter": true}]}]}

`type`: string | number | boolean | enum. `filter`: false | true (multi-select) | "range". Defaults: not required,
no filter, one value, shown in specs. `google` — only for product categories; the id and path come from Google's
taxonomy file. The tile image itself is a file the owner makes and puts into
tmp/products/_category-images/<slug>.png|jpg|webp; `image.scene` is the scene part of the generation prompt
(categories_pdf.py prints the whole prompt). `pipeline` is for the import scripts only and never sent to the shop.

`apply` creates what is missing as drafts (publishing is a separate, owner-approved step) and refuses a new
category without SEO title/description/H1, an image file and, for a product category, a Google category and a
description tier — unless `--allow-incomplete`. A category that already exists is never rewritten: with
`--extend` it gets the characteristics and list options the file adds, and SEO fields, the Google category and
the image where the shop has none; anything else that differs is reported and left for the admin UI.
Nothing is ever removed.
"""
import argparse, json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # `-I` leaves the script folder off sys.path
from fillando_api import (CATEGORY_IMAGES, REGISTRY, SEO_FIELDS, ApiError, Client, categories_offline,
                          categories_online, category_content, category_image_file, configuration, tree_page,
                          upload_image)

TYPES = ('string', 'number', 'boolean', 'enum')
SEMANTICS = ('generic', 'color', 'size', 'material', 'brand')
TIERS = ('researched', 'quick')
SLUG = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')
CHAR_KEYS = {'label', 'type', 'unit', 'required', 'filter', 'multiple', 'specs', 'semantic', 'options'}
SEO_LIMITS = {'title': 300, 'description': 1000, 'h1': 300, 'intro_html': 100000, 'bottom_html': 200000}
SEO_NAMES = {'title': 'Title', 'description': 'опис для пошуку', 'h1': 'H1', 'intro_html': 'текст над товарами',
             'bottom_html': 'текст під товарами'}
DEF_KEYS = ('key', 'label', 'value_type', 'unit', 'is_required', 'filter_enabled', 'filter_type',
            'visible_in_specs', 'multiple', 'semantic')


# ---------- file format ↔ shop definitions ----------

def compact(d):
    """A shop definition → the file's characteristic (defaults omitted)."""
    c = {'label': d['label'], 'type': d['value_type']}
    if d.get('unit'):
        c['unit'] = d['unit']
    if d['value_type'] == 'enum':
        c['options'] = [o['label'] for o in sorted(d['options'], key=lambda o: o['order'])]
    if d['is_required']:
        c['required'] = True
    if d['filter_enabled']:
        c['filter'] = 'range' if d['filter_type'] == 'range' else True
    if d['multiple']:
        c['multiple'] = True
    if not d['visible_in_specs']:
        c['specs'] = False
    if d.get('semantic', 'generic') != 'generic':
        c['semantic'] = d['semantic']
    return c


def definition(c, order):
    """The file's characteristic → the definitions input for a new characteristic."""
    flt = c.get('filter', False)
    return {'label': c['label'], 'value_type': c['type'], 'unit': c.get('unit'),
            'is_required': bool(c.get('required', False)), 'filter_enabled': bool(flt),
            'filter_type': None if not flt else ('range' if flt == 'range' else 'multi-select'),
            'visible_in_specs': bool(c.get('specs', True)), 'multiple': bool(c.get('multiple', False)),
            'semantic': c.get('semantic', 'generic'), 'order': order,
            'options': [{'label': label, 'order': i} for i, label in enumerate(c.get('options', []))]}


def seo_of(cat):
    """The file's SEO copy with every field present; blank is None, as the shop stores it."""
    seo = cat.get('seo') or {}
    return {f: (seo.get(f).strip() or None) if isinstance(seo.get(f), str) else None for f in SEO_FIELDS}


def incomplete(cat):
    """What a category still lacks before it should be created."""
    seo, missing = seo_of(cat), []
    missing += [f'немає SEO: {SEO_NAMES[f]}' for f in ('title', 'description', 'h1') if not seo[f]]
    if not category_image_file(cat['slug']):
        missing.append(f'немає зображення: покладіть файл у {os.path.relpath(CATEGORY_IMAGES)}/{cat["slug"]}.png')
    if cat['kind'] == 'product':
        if not cat.get('google'):
            missing.append('немає категорії Google (без неї товари гірше потрапляють у Merchant)')
        if (cat.get('pipeline') or {}).get('description_tier') not in TIERS:
            missing.append('не задано рівень описів (pipeline.description_tier)')
    return missing


def check_file(spec):
    """Mirror the shop's own rules so that a mistake stops here, before the first request."""
    errors, seen = [], {}
    cats = spec.get('categories')
    if not isinstance(cats, list):
        sys.exit('У файлі має бути {"categories": [...]}')
    for cat in cats:
        slug = cat.get('slug')
        where = f'«{slug}»'
        err = lambda text, where=where: errors.append(f'{where}: {text}')
        if not isinstance(slug, str) or not SLUG.match(slug) or len(slug) > 200:
            err('slug — малі латинські літери, цифри й дефіси')
        if slug in seen:
            err('slug повторюється')
        seen[slug] = cat
        if not isinstance(cat.get('name'), str) or not 1 <= len(cat['name'].strip()) <= 200:
            err('name обов’язковий, до 200 символів')
        if cat.get('kind') not in ('group', 'product'):
            err('kind — group або product')
        chars = cat.get('characteristics', [])
        if cat.get('kind') == 'group' and chars:
            err('у групи не буває характеристик')
        if len(chars) > 100:
            err('понад 100 характеристик')
        seo = cat.get('seo') or {}
        if not isinstance(seo, dict) or set(seo) - set(SEO_FIELDS):
            err(f'seo — об’єкт із полями {", ".join(SEO_FIELDS)}')
        else:
            for f, v in seo.items():
                if v is not None and (not isinstance(v, str) or len(v) > SEO_LIMITS[f]):
                    err(f'seo.{f} — текст до {SEO_LIMITS[f]} символів')
        google = cat.get('google')
        if google is not None:
            if cat.get('kind') == 'group':
                err('категорія Google буває лише в товарної категорії')
            elif not isinstance(google, dict) or set(google) != {'id', 'path'} or isinstance(google['id'], bool) or \
                    not isinstance(google['id'], int) or google['id'] <= 0 or \
                    not isinstance(google['path'], str) or not 1 <= len(google['path'].strip()) <= 500:
                err('google — {"id": число, "path": "шлях із таксономії Google"}')
        image = cat.get('image')
        if image is not None and (not isinstance(image, dict) or set(image) - {'scene', 'collage'} or
                                  not isinstance(image.get('scene', ''), str) or
                                  not isinstance(image.get('collage', False), bool)):
            err('image — {"scene": "сцена для промту англійською", "collage": true|false (кілька товарів, фото на кожен)}')
        pipe = cat.get('pipeline') or {}
        if pipe.get('description_tier') not in (None,) + TIERS:
            err(f'pipeline.description_tier — {" або ".join(TIERS)}')
        for field in ('packaging_g', 'default_weight_g'):
            v = pipe.get(field)
            if v is not None and (isinstance(v, bool) or not isinstance(v, int) or v < 0):
                err(f'pipeline.{field} — ціле число грамів')
        labels = set()
        for c in chars:
            cw = lambda text, c=c, err=err: err(f'«{c.get("label")}»: {text}')
            label = c.get('label')
            if not isinstance(label, str) or not 1 <= len(label.strip()) <= 200:
                cw('label обов’язковий, до 200 символів')
            if label in labels:
                cw('назва повторюється')
            labels.add(label)
            if set(c) - CHAR_KEYS:
                cw(f'невідомі поля: {", ".join(sorted(set(c) - CHAR_KEYS))}')
            t = c.get('type')
            if t not in TYPES:
                cw(f'type — один із {", ".join(TYPES)}')
            unit = c.get('unit')
            if unit is not None and (not isinstance(unit, str) or not 1 <= len(unit.strip()) <= 50):
                cw('unit — непорожній текст до 50 символів')
            if t == 'boolean' and unit:
                cw('у boolean не буває одиниці')
            options = c.get('options', [])
            if t == 'enum' and not options:
                cw('enum потребує options')
            if t != 'enum' and options:
                cw('options бувають лише в enum')
            if len(options) > 200 or len(set(options)) != len(options) or \
                    any(not isinstance(o, str) or not o.strip() for o in options):
                cw('options — до 200 різних непорожніх рядків')
            flt = c.get('filter', False)
            if flt not in (False, True, 'range'):
                cw('filter — false, true або "range"')
            if flt == 'range' and (t != 'number' or c.get('multiple')):
                cw('filter "range" лише для одного числа')
            sem = c.get('semantic', 'generic')
            if sem not in SEMANTICS:
                cw(f'semantic — один із {", ".join(SEMANTICS)}')
            if sem == 'brand' and t not in ('string', 'enum'):
                cw('бренд — текст або список')
            if sem == 'color' and (t != 'string' or c.get('multiple') or unit or flt):
                cw('колір — один текст без одиниці й без фільтра')
    for cat in cats:
        # The shop gives every new product category a required brand (no brand — no Google Merchant);
        # the file states it too, so that the batch table asks for the value before the upload does.
        if cat.get('kind') == 'product' and not any(
                isinstance(c, dict) and c.get('semantic') == 'brand' and c.get('required')
                for c in cat.get('characteristics') or []):
            errors.append(f'«{cat.get("slug")}»: потрібна обов’язкова характеристика бренду '
                          f'(semantic "brand", required true) — сайт додає її кожній новій категорії')
        parent = cat.get('parent')
        if parent is not None and parent in seen and seen[parent].get('kind') != 'group':
            errors.append(f'«{cat.get("slug")}»: батько «{parent}» має бути групою')
    if errors:
        sys.exit('Помилки у файлі категорій:\n  ' + '\n  '.join(errors))
    return cats


def ordered(cats):
    """Parents before children."""
    by, out, state = {c['slug']: c for c in cats}, [], {}

    def visit(c):
        if state.get(c['slug']) == 'done':
            return
        if state.get(c['slug']) == 'open':
            sys.exit(f'«{c["slug"]}»: цикл у батьках')
        state[c['slug']] = 'open'
        if c.get('parent') in by:
            visit(by[c['parent']])
        state[c['slug']] = 'done'
        out.append(c)

    for c in cats:
        visit(c)
    return out


# ---------- comparison ----------

def compare(cat, target, slug_of):
    """→ (conflicts, additions, notes) for a category that already exists in the shop.

    additions: ('characteristic', c) | ('options', c, [labels]) | ('seo', field) | ('google',) | ('image', path)
    """
    conflicts, additions, notes = [], [], []
    if target['kind'] != cat['kind']:
        conflicts.append(f'тип на сайті — {target["kind"]}, у файлі — {cat["kind"]}')
    parent = slug_of.get(target['parent_id']) if target['parent_id'] else None
    if parent != cat.get('parent'):
        conflicts.append(f'батько на сайті — {parent}, у файлі — {cat.get("parent")}')
    if target['name'] != cat['name']:
        conflicts.append(f'назва на сайті — «{target["name"]}», у файлі — «{cat["name"]}»')
    if target['status'] == 'archived':
        conflicts.append('категорія на сайті в архіві')
    existing = {d['label']: d for d in target['definitions'] or []}
    wanted = {c['label'] for c in cat.get('characteristics', [])}
    for c in cat.get('characteristics', []):
        old = existing.get(c['label'])
        if not old:
            additions.append(('characteristic', c))
            continue
        was, now = compact(old), dict(c)
        new_options = [o for o in now.get('options', []) if o not in was.get('options', [])]
        gone = [o for o in was.get('options', []) if o not in now.get('options', [])]
        was.pop('options', None), now.pop('options', None)
        norm = lambda x: {'required': False, 'filter': False, 'multiple': False, 'specs': True,
                          'semantic': 'generic', 'unit': None, **x}
        diff = [k for k in sorted(CHAR_KEYS - {'options'}) if norm(was).get(k) != norm(now).get(k)]
        if diff:
            conflicts.append(f'«{c["label"]}» відрізняється: ' + '; '.join(
                f'{k}: на сайті {norm(was).get(k)!r}, у файлі {norm(now).get(k)!r}' for k in diff))
        if new_options:
            additions.append(('options', c, new_options))
        if gone:
            notes.append(f'«{c["label"]}»: на сайті є варіанти, яких немає у файлі: {", ".join(gone)}')
    extra = [label for label in existing if label not in wanted]
    if extra and cat['kind'] == 'product':
        notes.append('на сайті є характеристики, яких немає у файлі: ' + ', '.join(extra))
    # content: the file only fills what the shop does not have
    seo, site = seo_of(cat), target['seo'] or {}
    for f in SEO_FIELDS:
        if seo[f] and not site.get(f):
            additions.append(('seo', f))
        elif seo[f] and site.get(f) and seo[f] != site[f].strip():
            notes.append(f'SEO «{SEO_NAMES[f]}» на сайті інший, ніж у файлі (сайт не змінюється)')
    if cat.get('google'):
        if not target['google']:
            additions.append(('google',))
        elif target['google'].get('id') != cat['google']['id']:
            notes.append(f'категорія Google на сайті — {target["google"].get("id")}, у файлі — {cat["google"]["id"]} '
                         '(сайт не змінюється)')
    if not target['image']:
        path = category_image_file(cat['slug'])
        if path:
            additions.append(('image', path))
        else:
            notes.append(f'на сайті немає зображення; файлу {cat["slug"]}.png у _category-images теж немає')
    return conflicts, additions, notes


def describe(c):
    bits = [c['type'] + (f', {c["unit"]}' if c.get('unit') else '')]
    if c.get('options'):
        bits.append('варіанти: ' + ', '.join(c['options']))
    if c.get('required'):
        bits.append('обов’язкова')
    if c.get('filter'):
        bits.append('фільтр-діапазон' if c['filter'] == 'range' else 'фільтр')
    if c.get('multiple'):
        bits.append('кілька значень')
    if c.get('specs') is False:
        bits.append('не показується в характеристиках')
    if c.get('semantic', 'generic') != 'generic':
        bits.append(c['semantic'])
    return f'{c["label"]} ({"; ".join(bits)})'


def describe_addition(a):
    if a[0] == 'characteristic':
        return describe(a[1])
    if a[0] == 'options':
        return f'«{a[1]["label"]}»: нові варіанти {", ".join(a[2])}'
    if a[0] == 'seo':
        return f'SEO: {SEO_NAMES[a[1]]}'
    if a[0] == 'google':
        return 'категорія Google'
    return f'зображення з {os.path.basename(a[1])}'


def plan(cats, target):
    """→ (steps, conflicts, incomplete); prints the comparison. A step: ('create', cat) | ('extend', cat, additions)."""
    slug_of = {t['id']: slug for slug, t in target.items()}
    steps, conflicts_total, lacking = [], 0, 0
    for cat in ordered(cats):
        slug = cat['slug']
        if slug not in target:
            parent = cat.get('parent')
            if parent is not None and parent not in target and parent not in {c['slug'] for c in cats}:
                print(f'✗ {slug}: батька «{parent}» немає ні на сайті, ні у файлі')
                conflicts_total += 1
                continue
            if parent in target and target[parent]['kind'] != 'group':
                print(f'✗ {slug}: батько «{parent}» на сайті — товарна категорія, а не група')
                conflicts_total += 1
                continue
            print(f'+ {slug}: створити {"групу" if cat["kind"] == "group" else "товарну категорію"} '
                  f'«{cat["name"]}» у {parent or "корені"}')
            for c in cat.get('characteristics', []):
                print(f'    + {describe(c)}')
            seo = seo_of(cat)
            for f in SEO_FIELDS:
                if seo[f]:
                    print(f'    + SEO {SEO_NAMES[f]}: {seo[f][:90]}{"…" if len(seo[f]) > 90 else ""}')
            if cat.get('google'):
                print(f'    + Google: {cat["google"]["id"]} — {cat["google"]["path"]}')
            image = category_image_file(slug)
            if image:
                print(f'    + зображення: {os.path.basename(image)}')
            for text in incomplete(cat):
                print(f'    ! {text}')
                lacking += 1
            steps.append(('create', cat))
            continue
        conflicts, additions, notes = compare(cat, target[slug], slug_of)
        mark = '✗' if conflicts else ('~' if additions else '=')
        print(f'{mark} {slug}: ' + ('є на сайті, збігається' if mark == '=' else
                                    'є на сайті, файл додає нове' if mark == '~' else 'є на сайті, РОЗБІЖНОСТІ'))
        for text in conflicts:
            print(f'    ✗ {text}')
        for a in additions:
            print(f'    + {describe_addition(a)}')
        for text in notes:
            print(f'    · {text}')
        conflicts_total += len(conflicts)
        if additions and not conflicts:
            steps.append(('extend', cat, additions))
    return steps, conflicts_total, lacking


# ---------- writing ----------

def merged(cat, existing):
    """Definitions input: what the shop has (keys and ids kept, nothing dropped) plus what the file adds."""
    old = {d['label']: d for d in existing}
    keep = lambda p: {**{k: p[k] for k in DEF_KEYS},
                      'options': [{'id': o['id'], 'label': o['label'], 'order': o['order']} for o in p['options']]}
    out, used = [], set()
    for c in cat.get('characteristics', []):
        prev = old.get(c['label'])
        if prev:  # an existing characteristic keeps its settings; only new list options are added
            d = keep(prev)
            have = {o['label'] for o in d['options']}
            top = max([o['order'] for o in d['options']], default=-1)
            for label in c.get('options', []):
                if label not in have:
                    top += 1
                    d['options'].append({'label': label, 'order': top})
            used.add(c['label'])
        else:
            d = definition(c, 0)
        out.append(d)
    out += [keep(p) for p in existing if p['label'] not in used]
    for i, d in enumerate(out):
        d['order'] = i
    return out


def write_definitions(client, target, cat):
    slug = cat['slug']
    revision = configuration(client, target, slug)
    existing = target[slug]['definitions']
    body = merged(cat, existing)
    strip = lambda ds: [{**{k: v for k, v in d.items() if k not in ('order', 'options')},
                         'options': [o['label'] for o in d['options']]} for d in ds]
    if strip(body) == strip(sorted(existing, key=lambda d: d['order'])):
        return
    res = client.write('PATCH', f'/categories/{target[slug]["id"]}/admin/definitions',
                       {'expected_revision': revision, 'definitions': body})
    print(f'~ {slug}: характеристик {len(body)} (revision {res["revision"]})')


def write_content(client, target, cat, seo_fields, google, image):
    """SEO fields, the Google category and the image — only the parts named by the caller."""
    slug, t = cat['slug'], target[cat['slug']]
    revision = lambda: tree_page(client)[1]
    if seo_fields:
        category_content(client, target, slug)
        seo = {f: (seo_of(cat)[f] if f in seo_fields else (t['seo'] or {}).get(f)) for f in SEO_FIELDS}
        res = client.write('PATCH', f'/categories/{t["id"]}/admin/seo', {'expected_revision': revision(), 'seo': seo})
        t['seo'] = seo
        print(f'~ {slug}: SEO — {", ".join(SEO_NAMES[f] for f in seo_fields)} (revision {res["revision"]})')
    if google:
        res = client.write('PATCH', f'/categories/{t["id"]}/admin/export',
                           {'expected_revision': revision(), 'google_product_category': cat['google']})
        t['google'] = cat['google']
        print(f'~ {slug}: категорія Google {cat["google"]["id"]} (revision {res["revision"]})')
    if image:
        url = upload_image(client, 'category', t['id'], image)
        res = client.write('PATCH', f'/categories/{t["id"]}/admin/details',
                           {'name': t['name'], 'image': url, 'expected_revision': revision()})
        t['image'] = url
        print(f'~ {slug}: зображення {os.path.basename(image)} (revision {res["revision"]})')


def apply(client, steps, target, extend):
    caps = client.call('GET', '/categories/admin/capabilities')
    if not caps.get('draft_writes_enabled'):
        sys.exit('Запис у каталог зараз закритий (draft_writes_enabled = false)')
    for step in steps:
        kind, cat = step[0], step[1]
        slug = cat['slug']
        if kind == 'extend':
            if not extend:
                print(f'· {slug}: доповнення пропущено (потрібен --extend)')
                continue
            additions = step[2]
            if any(a[0] in ('characteristic', 'options') for a in additions):
                write_definitions(client, target, cat)
            write_content(client, target, cat, [a[1] for a in additions if a[0] == 'seo'],
                          any(a[0] == 'google' for a in additions),
                          next((a[1] for a in additions if a[0] == 'image'), None))
            continue
        parent = target[cat['parent']]['id'] if cat.get('parent') else None
        siblings = [t['order'] for t in target.values() if t['parent_id'] == parent]
        res = client.write('POST', '/categories/drafts', {
            'parent_id': parent, 'order': max(siblings, default=-1) + 1, 'expected_revision': tree_page(client)[1],
            'name': cat['name'], 'slug': slug, 'kind': cat['kind']})
        target[slug] = {'id': res['category_id'], 'kind': cat['kind'], 'name': cat['name'], 'parent_id': parent,
                        'status': 'draft', 'order': max(siblings, default=-1) + 1, 'definitions': None,
                        'image': None, 'seo': dict.fromkeys(SEO_FIELDS), 'google': None, 'content': True}
        print(f'+ {slug}: створено чернетку {res["category_id"]} (revision {res["revision"]})')
        if cat['kind'] == 'product':
            write_definitions(client, target, cat)
        seo = seo_of(cat)
        write_content(client, target, cat, [f for f in SEO_FIELDS if seo[f]],
                      cat['kind'] == 'product' and bool(cat.get('google')), category_image_file(slug))


# ---------- export ----------

def export(path, target, slugs, client):
    spec = json.load(open(path, encoding='utf-8')) if os.path.exists(path) else {'categories': []}
    known = {c['slug']: c for c in spec['categories']}
    slug_of = {t['id']: slug for slug, t in target.items()}
    wanted = set(slugs or [s for s, t in target.items() if t['status'] != 'archived'])
    missing = wanted - set(target)
    if missing:
        sys.exit('Немає на сайті: ' + ', '.join(sorted(missing)))
    for slug in list(wanted):  # a category brings its ancestors
        parent = target[slug]['parent_id']
        while parent:
            wanted.add(slug_of[parent])
            parent = target[slug_of[parent]]['parent_id']
    for slug in sorted(wanted, key=lambda s: (target[s]['parent_id'] or '', target[s]['order'])):
        t, old = target[slug], known.get(slug) or {}
        if t['definitions'] is None:
            configuration(client, target, slug) if t['kind'] == 'product' else t.update(definitions=[])
        if not t['content']:
            category_content(client, target, slug)
        entry = {'slug': slug, 'name': t['name'], 'kind': t['kind'],
                 'parent': slug_of[t['parent_id']] if t['parent_id'] else None,
                 'seo': {f: (t['seo'] or {}).get(f) for f in SEO_FIELDS}}
        if old.get('image'):
            entry['image'] = old['image']  # the prompt scene lives only in the file
        if t['kind'] == 'product':
            g = t['google']
            entry['google'] = {'id': g['id'], 'path': g['path']} if g else None
            entry['pipeline'] = old.get('pipeline') or \
                {'description_tier': None, 'packaging_g': None, 'default_weight_g': None}
            entry['characteristics'] = [compact(d) for d in sorted(t['definitions'], key=lambda d: d['order'])]
        known[slug] = entry
    spec['categories'] = ordered(list(known.values()))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(spec, fh, ensure_ascii=False, indent=1)
        fh.write('\n')
    print(f'{len(wanted)} категорій записано в {path} (усього у файлі {len(known)})')


def connect(a):
    """→ (client | None, target) for --base or --categories-json."""
    if a.base:
        client = Client(a.base)
        client.login()
        return client, categories_online(client)
    return None, categories_offline(a.categories_json)


def select(cats, only):
    """The categories named by --only, with their parents."""
    if not only:
        return cats
    by = {c['slug']: c for c in cats}
    unknown = set(only) - set(by)
    if unknown:
        sys.exit('Немає у файлі: ' + ', '.join(sorted(unknown)))
    keep = set(only)
    for slug in only:
        parent = by[slug].get('parent')
        while parent in by:
            keep.add(parent)
            parent = by[parent].get('parent')
    return [c for c in cats if c['slug'] in keep]


def load_existing(client, target, cats):
    """Definitions and content of the file's categories that the shop already has."""
    for cat in cats:
        t = target.get(cat['slug'])
        if not t:
            continue
        if t['definitions'] is None:
            configuration(client, target, cat['slug']) if t['kind'] == 'product' else t.update(definitions=[])
        if not t['content']:
            category_content(client, target, cat['slug'])


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('command', choices=('plan', 'apply', 'export'))
    ap.add_argument('rest', nargs='*', help='файл категорій (plan/apply) або файл і slug-и (export)')
    ap.add_argument('--base', help='API: http://localhost:9001 або https://api.fillando.com')
    ap.add_argument('--categories-json', help='офлайн: категорії, вивантажені з копії бази')
    ap.add_argument('--only', nargs='+', metavar='SLUG', help='plan/apply: лише ці категорії з файлу (батьки додаються)')
    ap.add_argument('--extend', action='store_true',
                    help='apply: доповнити наявні категорії тим, чого на сайті немає')
    ap.add_argument('--allow-incomplete', action='store_true',
                    help='apply: створювати категорії без SEO, зображення чи категорії Google')
    a = ap.parse_args()
    if bool(a.base) == bool(a.categories_json):
        ap.error('потрібен рівно один із --base і --categories-json')
    if a.command == 'apply' and not a.base:
        ap.error('apply потребує --base')
    path = os.path.abspath(a.rest[0]) if a.rest and a.rest[0].endswith('.json') else REGISTRY
    slugs = a.rest[1:] if a.rest and a.rest[0].endswith('.json') else a.rest
    client, target = connect(a)
    if a.command == 'export':
        return export(path, target, slugs, client)
    if slugs:
        ap.error('зайві аргументи; для вибору категорій є --only')
    cats = select(check_file(json.load(open(path, encoding='utf-8'))), a.only)
    load_existing(client, target, cats)
    steps, conflicts, lacking = plan(cats, target)
    creates = sum(1 for s in steps if s[0] == 'create')
    print(f'\n{len(cats)} категорій у файлі: створити {creates}, доповнити {len(steps) - creates}, '
          f'розбіжностей {conflicts}, незаповненого в нових {lacking}')
    if conflicts:
        sys.exit('Є розбіжності: виправте файл або категорію в адмінці. Нічого не записано.')
    if a.command == 'apply' and steps:
        if lacking and not a.allow_incomplete:
            sys.exit('Нові категорії заповнені не повністю (рядки «!»). Доповніть файл і зображення '
                     'або додайте --allow-incomplete. Нічого не записано.')
        apply(client, steps, target, a.extend)


if __name__ == '__main__':
    try:
        main()
    except ApiError as e:
        sys.exit(f'Помилка API: {e}')
