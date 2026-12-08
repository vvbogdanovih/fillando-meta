"""After the drafts are created: what the shop actually has for a batch, and its publication.

    python3 -I batch_release.py report  <batch_dir> --base https://api.fillando.com
    python3 -I batch_release.py publish <batch_dir> --base https://api.fillando.com            # shows the plan
    python3 -I batch_release.py publish <batch_dir> --base https://api.fillando.com --write    # after the owner's «так»

`report` reads every product of the batch back from the shop and compares it with product.json: the SKUs,
`prom_id`, photos, weight, status and the shop's own readiness check. It writes <batch_dir>/report.md
(report.local.md for a local backend).
`publish` makes the batch visible: a category that is still a draft is published (parents first), and the shop
activates all its ready SKUs with it; in a category that is already public each ready draft SKU of the batch
is activated one by one. A product the shop considers incomplete stays a draft and is listed. Without `--write`
nothing is changed. Unpublishing is not here on purpose: that is done in the admin.
For a product the batch only adds SKUs to (`fillando.existing_product`) both commands look at the batch's SKUs
only: the product's other SKUs are not the batch's business.
"""
import argparse, glob, json, os, sys, urllib.parse
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # `-I` leaves the script folder off sys.path
from fillando_api import LOCAL_HOSTS, PRODUCTS, UPLOAD_DIR, ApiError, Client, categories_online, tree_page

ISSUE = {'REQUIRED_ATTRIBUTE': 'не заповнена обов’язкова характеристика', 'DESCRIPTION_REQUIRED': 'немає опису',
         'DRAFT_VARIANT_REQUIRED': 'немає SKU, який можна активувати', 'SHIPPING_WEIGHT_UNKNOWN': 'немає ваги',
         'PRICE_REQUIRED': 'немає ціни', 'IMAGE_REQUIRED': 'немає фото', 'STOCK_INVALID': 'некоректний залишок'}
STATUS = {'draft': 'чернетка', 'active': 'активний', 'archived': 'архів'}


def collect(client, batch_dir, base):
    """→ (products, cats). A product: {rel, local, id | None, detail | None, category, problems}."""
    cats = categories_online(client)
    host = urllib.parse.urlparse(base).netloc.replace(':', '_')
    path = os.path.join(UPLOAD_DIR, f'{host}.json')
    state = json.load(open(path)) if os.path.exists(path) else {}
    products = []
    for pj in sorted(glob.glob(os.path.join(glob.escape(batch_dir), '*', 'product.json'))):
        local = json.load(open(pj, encoding='utf-8'))
        rel = os.path.relpath(os.path.dirname(pj), PRODUCTS)
        slug = (local.get('fillando') or {}).get('category')
        extends = (local.get('fillando') or {}).get('existing_product')
        item = {'rel': rel, 'local': local, 'id': extends or state.get(rel), 'detail': None, 'category': slug,
                'problems': [], 'extends': bool(extends)}
        products.append(item)
        def detail():
            try:
                return client.call('GET', f'/products/{item["id"]}/admin/typed-draft')
            except ApiError as e:
                if '→ 404' not in str(e):
                    raise
                return None  # the state file is from another copy of the database

        d = detail() if item['id'] else None
        if not d and slug in cats and not extends:  # created by another machine, before the state file, or the database was replaced
            found = client.call('GET', f'/products/admin/typed-drafts?category_id={cats[slug]["id"]}&q='
                                + urllib.parse.quote(local['name'][:100]))
            item['id'] = next((i['id'] for i in found['items'] if i['name'] == local['name']), None)
            d = detail() if item['id'] else None
        if not d:
            item['id'] = None
            item['problems'].append('товар не створено на сайті')
            continue
        item['detail'] = d
        shop = {str(v.get('prom_id')): v for v in d['details']['variants']}
        mine = {str(v['prom_id']): v for v in local['variants']}
        for pid in sorted(set(mine) - set(shop)):
            item['problems'].append(f'SKU {mine[pid]["vendor_product_sku"]} (prom {pid}) немає на сайті')
        for pid in sorted(set(shop) - set(mine)) if not extends else ():
            item['problems'].append(f'на сайті є SKU з prom_id {pid}, якого немає в партії')
        for pid in sorted(set(mine) & set(shop)):
            sku = mine[pid]['vendor_product_sku']
            if len(shop[pid]['images']) != len(mine[pid]['images']):
                item['problems'].append(f'{sku}: фото на сайті {len(shop[pid]["images"])}, у партії {len(mine[pid]["images"])}')
            if (shop[pid].get('weight_g') or None) != (mine[pid].get('weight_g') or None):
                item['problems'].append(f'{sku}: вага на сайті {shop[pid].get("weight_g")}, у партії {mine[pid].get("weight_g")}')
        for issue in d['readiness']['issues']:
            item['problems'].append('не готовий: ' + ISSUE.get(issue['code'], issue['code'])
                                    + (f' ({issue["field"]})' if issue['code'] == 'REQUIRED_ATTRIBUTE' else ''))
    return products, cats


def variants(item):
    """Shop SKUs of a product with status and details joined: [{id, sku, status, price, weight_g, images, …}]."""
    d = item['detail']
    details = {v['id']: v for v in d['details']['variants']}
    rows = [{**details.get(v['id'], {}), **v} for v in d['variants']]
    if item.get('extends'):  # only the SKUs this batch added
        mine = {str(v['prom_id']) for v in item['local']['variants']}
        rows = [v for v in rows if str(v.get('prom_id')) in mine]
    return rows


def report(client, batch_dir, base):
    products, cats = collect(client, batch_dir, base)
    by_id = {c['id']: slug for slug, c in cats.items()}
    lines = [f'# Звіт партії {os.path.basename(batch_dir)}', '',
             f'{datetime.now().strftime("%d.%m.%Y %H:%M")} · {base} · лише читання', '']
    created = [p for p in products if p['detail']]
    skus = [v for p in created for v in variants(p)]
    count = lambda status: sum(1 for v in skus if v['status'] == status)
    ready = sum(1 for p in created if p['detail']['readiness']['data_ready'])
    no_weight = sum(1 for v in skus if not v.get('weight_g'))
    summary = [f'Товарів у партії: {len(products)}, на сайті: {len(created)}',
               f'SKU на сайті: {len(skus)} — активних {count("active")}, чернеток {count("draft")}, в архіві {count("archived")}',
               f'Товарів, які сайт вважає готовими до публікації: {ready} з {len(created)}',
               f'SKU без ваги: {no_weight}',
               f'Товарів із зауваженнями: {sum(1 for p in products if p["problems"])}']
    lines += [f'- {s}' for s in summary] + ['', '## Категорії', '', '| Категорія | Стан на сайті | Товарів партії |', '|---|---|---|']
    for slug in sorted({p['category'] for p in products if p['category']}):
        state = STATUS.get(cats[slug]['status'], cats[slug]['status']) if slug in cats else 'немає на сайті'
        lines.append(f'| {cats[slug]["name"] if slug in cats else slug} (`{slug}`) | {state} | '
                     f'{sum(1 for p in products if p["category"] == slug)} |')
    lines += ['', '## Товари', '', '| Товар | Артикул | Prom ID | Стан | Ціна | Вага, г | Фото | Зауваження |', '|---|---|---|---|---|---|---|---|']
    for p in products:
        if not p['detail']:
            lines.append(f'| {p["rel"]} | — | — | — | — | — | — | {"; ".join(p["problems"])} |')
            continue
        for i, v in enumerate(variants(p)):
            lines.append(f'| {p["rel"] if i == 0 else ""} | {v.get("vendor_product_sku") or v["sku"]} | {v.get("prom_id") or "—"} | '
                         f'{STATUS.get(v["status"], v["status"])} | {v.get("price")} | {v.get("weight_g") or "—"} | '
                         f'{len(v.get("images") or [])} | {"; ".join(p["problems"]) if i == 0 else ""} |')
    host = urllib.parse.urlparse(base).hostname
    out = os.path.join(batch_dir, 'report.md' if host not in LOCAL_HOSTS else 'report.local.md')
    with open(out, 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n')
    print('\n'.join(summary))
    for p in products:
        for text in p['problems']:
            print(f'  {p["rel"]}: {text}')
    print(out)


def publish(client, batch_dir, base, write):
    products, cats = collect(client, batch_dir, base)
    by_id = {c['id']: slug for slug, c in cats.items()}
    missing = [p['rel'] for p in products if not p['detail']]
    if missing:
        sys.exit('Ще не створено на сайті: ' + ', '.join(missing) + '. Спершу upload_fillando.py.')
    # draft categories of the batch, parents first
    chain = []
    for slug in sorted({p['category'] for p in products}):
        branch, cur = [], slug
        while cur:
            branch.append(cur)
            cur = by_id.get(cats[cur]['parent_id']) if cats[cur]['parent_id'] else None
        for s in reversed(branch):
            if cats[s]['status'] == 'draft' and s not in chain:
                chain.append(s)
    for slug in chain:
        mine = [p for p in products if p['category'] == slug]
        ready = sum(1 for p in mine if p['detail']['readiness']['data_ready'])
        note = f' — стануть активними всі її готові SKU (з партії готових товарів: {ready} з {len(mine)})' if mine else ''
        print(f'{"+" if write else "·"} опублікувати категорію «{cats[slug]["name"]}» ({slug}){note}')
        if write:
            res = client.write('POST', f'/categories/{cats[slug]["id"]}/admin/publication',
                               {'action': 'publish', 'expected_revision': tree_page(client)[1]})
            print(f'    змінено SKU: {res.get("changed_variants")} (revision {res["revision"]})')
            for s in res.get('skipped_products') or []:
                print(f'    лишився чернеткою: {s["name"]} — {", ".join(ISSUE.get(i, i) for i in s["issues"])}')
    done = skipped = 0
    for p in products:
        if p['category'] in chain:
            continue  # its SKUs go with the category
        d = p['detail']
        drafts = [v for v in variants(p) if v['status'] == 'draft']
        if not drafts:
            continue
        if not d['readiness']['data_ready']:
            skipped += 1
            print(f'✗ {p["rel"]}: сайт вважає товар неготовим — ' + '; '.join(t for t in p['problems'] if t.startswith('не готовий')))
            continue
        for v in drafts:
            print(f'{"+" if write else "·"} активувати {p["rel"]} / {v["sku"]}')
            if write:
                d = client.call('GET', f'/products/{p["id"]}/admin/typed-draft')  # the revision moves with every write
                client.write('PATCH', f'/products/{p["id"]}/admin/typed-draft', {
                    'expected_revision': d['revision'], 'name': d['name'], 'attributes_v2': d['attributes_v2'],
                    'variant_axis': d['variant_axis'],
                    'variants': [{'id': x['id'], 'variant_value': x['variant_value']} for x in d['variants']],
                    'variant_action': {'type': 'status', 'id': v['id'], 'status': 'active'}})
            done += 1
    verb = 'Виконано' if write else 'План (нічого не змінено; для запису додайте --write після «так» власника)'
    print(f'{verb}: категорій до публікації {len(chain)}, SKU до активації поштучно {done}, неготових товарів {skipped}')


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('command', choices=('report', 'publish'))
    ap.add_argument('batch_dir')
    ap.add_argument('--base', required=True, help='API: http://localhost:9001 або https://api.fillando.com')
    ap.add_argument('--write', action='store_true', help='publish: справді опублікувати')
    a = ap.parse_args()
    batch_dir = os.path.abspath(a.batch_dir.rstrip('/'))
    client = Client(a.base)
    client.login()
    if a.command == 'report':
        report(client, batch_dir, a.base)
    else:
        publish(client, batch_dir, a.base, a.write)


if __name__ == '__main__':
    try:
        main()
    except ApiError as e:
        sys.exit(f'Помилка API: {e}')
