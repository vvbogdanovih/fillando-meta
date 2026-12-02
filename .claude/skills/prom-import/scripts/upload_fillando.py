"""Upload prepared products (tmp/products/<Партія>/<товар>/product.json) to Fillando as catalog-v2 drafts.

    python3 -I upload_fillando.py --base https://api.fillando.com --dry-run tmp/products/BMS   # read-only check
    python3 -I upload_fillando.py --base https://api.fillando.com tmp/products/BMS             # create the drafts
    python3 -I upload_fillando.py --base http://localhost:9001 tmp/products/BMS/JK-B2A8S       # one product
    python3 -I upload_fillando.py --categories-json cats.json --dry-run all                    # offline, no server

A folder argument is a product folder, a batch folder (all its products) or «all». `--dry-run` with `--base`
only reads: it resolves every value against the live category configuration, finds the supplier and tells which
products already exist — nothing is created and no photo is uploaded.

Each product.json needs a `fillando` block: {"category": "<slug>", "axis": "<label>"|null,
"values": {"<characteristic label>": value | [values]}}. Labels and list options are resolved
to definition keys / option ids from the category configuration; anything unknown stops the run
before a single write. Login comes from tmp/.fillando-admin.env (FILLANDO_EMAIL,
FILLANDO_PASSWORD) — never printed. State per host in tmp/products/_upload/<host>.json makes a
re-run skip what is already created; a product found by name in its category is skipped too.
Writes are sequential: every create sends the catalog-wide `expected_revision`.
"""
import argparse, glob, hashlib, html as htmllib, json, os, re, secrets, sys, uuid
import urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # `-I` leaves the script folder off sys.path
from fillando_api import (PRODUCTS, colors_by_name, UPLOAD_DIR, ApiError, Client, categories_offline, categories_online,
                          configuration, resolve)


def quill_delta(html):
    text = re.sub(r'</(p|li)>', '\n', html)
    text = re.sub(r'<br\s*/?>', '\n', text)
    text = htmllib.unescape(re.sub(r'<[^>]+>', '', text))
    text = re.sub(r'\n{2,}', '\n', text).strip() + '\n'
    return {'ops': [{'insert': text}]}


# ---------- images ----------

class Images:
    """Local webp → public URL. A cached URL is reused only on the same storage (same URL prefix)."""

    def __init__(self, client):
        self.client = client
        self.path = os.path.join(UPLOAD_DIR, 'images.json')
        self.cache = json.load(open(self.path)) if os.path.exists(self.path) else {}
        self.prefix = None

    def save(self):
        os.makedirs(UPLOAD_DIR, exist_ok=True)
        json.dump(self.cache, open(self.path, 'w'), ensure_ascii=False, indent=1)

    def presign(self, entity, count):
        res = self.client.call('POST', '/upload/presign', {'files': [
            {'entityType': 'product', 'entityId': entity, 'contentType': 'image/webp'} for _ in range(count)]})
        files = res['files']
        if self.prefix is None and files:
            self.prefix = files[0]['publicUrl'].split('/products/')[0]
        return files

    def urls(self, files):
        """files: absolute local paths, in display order → public URLs (uploads what is not cached)."""
        if self.prefix is None:
            self.presign(secrets.token_hex(12), 1)  # learn the storage prefix; nothing is uploaded
        out, todo = {}, []
        for f in files:
            rel = os.path.relpath(f, PRODUCTS)
            sha = hashlib.sha256(open(f, 'rb').read()).hexdigest()
            hit = self.cache.get(rel)
            if hit and hit['sha256'] == sha and hit['url'].startswith(self.prefix + '/'):
                out[f] = hit['url']
            else:
                todo.append((f, rel, sha))
        if todo:
            slots = self.presign(secrets.token_hex(12), len(todo))

            def put(pair):
                (f, rel, sha), slot = pair
                req = urllib.request.Request(slot['uploadUrl'], data=open(f, 'rb').read(), method='PUT',
                                             headers={'Content-Type': 'image/webp'})
                with urllib.request.urlopen(req, timeout=120) as res:
                    if res.status not in (200, 204):
                        raise ApiError(f'S3 PUT {rel} → {res.status}')

            # the PUTs go straight to the storage and do not touch the catalogue revision: safe in parallel
            with ThreadPoolExecutor(max_workers=6) as pool:
                list(pool.map(put, zip(todo, slots)))
            res = self.client.call('POST', '/upload/confirm', {'keys': [s['key'] for s in slots]})
            if res.get('failed'):
                raise ApiError(f'confirm failed: {res["failed"]}')
            for (f, rel, sha), slot in zip(todo, slots):
                out[f] = slot['publicUrl']
                self.cache[rel] = {'sha256': sha, 'url': slot['publicUrl']}
            self.save()
        return [out[f] for f in files]


# ---------- main ----------

def product_dirs(args):
    if args == ['all']:
        return sorted(os.path.dirname(p) for p in glob.glob(os.path.join(PRODUCTS, '*', '*', 'product.json'))
                      if not os.path.relpath(p, PRODUCTS).startswith('_'))
    out = []
    for a in args:
        d = os.path.abspath(a.rstrip('/'))
        if os.path.exists(os.path.join(d, 'product.json')):
            out.append(d)
        else:  # a batch folder
            found = sorted(os.path.dirname(p) for p in glob.glob(os.path.join(glob.escape(d), '*', 'product.json')))
            if not found:
                sys.exit(f'{a}: тут немає ні product.json, ні тек товарів')
            out += found
    return out


def existing(client, cat, name):
    """The id of a product with exactly this name in the category, or None."""
    found = client.call('GET', f'/products/admin/typed-drafts?category_id={cat["id"]}&q='
                        + urllib.parse.quote(name[:100]))
    return next((i['id'] for i in found['items'] if i['name'] == name), None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', help='API base: http://localhost:3000 or https://api.fillando.com')
    ap.add_argument('--dry-run', action='store_true', help='resolve and print, no writes')
    ap.add_argument('--categories-json', help='offline: categories exported from the DB (with attribute_definitions)')
    ap.add_argument('dirs', nargs='+', help='product folders, or «all»')
    a = ap.parse_args()
    if not a.base and not a.categories_json:
        ap.error('потрібен --base або --categories-json')
    if a.categories_json and not a.dry_run:
        ap.error('--categories-json лише з --dry-run')

    client = None
    if a.categories_json:
        cats = categories_offline(a.categories_json)
    else:
        client = Client(a.base)
        client.login()
        cats = categories_online(client)
    colors = None  # loaded once, when a product varies by colour

    dirs = product_dirs(a.dirs)
    plans = []
    for d in dirs:  # resolve everything before the first write
        rel = os.path.relpath(d, PRODUCTS)
        p = json.load(open(os.path.join(d, 'product.json')))
        slug = p.get('fillando', {}).get('category')
        if not slug:
            sys.exit(f'{rel}: немає блоку fillando — спершу batch_table.py apply')
        if slug not in cats:
            sys.exit(f'{rel}: категорії «{slug}» немає')
        if cats[slug]['definitions'] is None:
            configuration(client, cats, slug)
        try:
            defs = {d['label']: d for d in cats[slug]['definitions']}
            if client and colors is None and (defs.get(p['fillando'].get('axis')) or {}).get('semantic') == 'color':
                colors = colors_by_name(client)
            attrs, axis, values = resolve(p, cats[slug], colors)
        except ValueError as e:
            sys.exit(f'{rel}: {e}')
        images = [[os.path.join(d, i) for i in v['images']] for v in p['variants']]
        for group in images:
            for f in group:
                if not os.path.exists(f):
                    sys.exit(f'{rel}: немає фото {f}')
        desc = os.path.join(d, 'description.html')
        if not os.path.exists(desc) or not open(desc, encoding='utf-8').read().strip():
            sys.exit(f'{rel}: немає перевіреного опису description.html')
        html = open(desc, encoding='utf-8').read().strip()
        plans.append(dict(rel=rel, product=p, slug=slug, attrs=attrs, axis=axis, values=values, images=images, html=html))

    defs_label = {}
    for c in cats.values():
        for dfn in c['definitions'] or []:
            defs_label[dfn['key']] = dfn
    for pl in plans:
        shown = {}
        for at in pl['attrs']:
            dfn = defs_label[at['k']]
            v = next((o['label'] for o in dfn.get('options', []) if o['id'] == at['v']), at['v'])
            shown.setdefault(dfn['label'], []).append(v)
        print(f"• {pl['rel']} → {pl['slug']}\n    {pl['product']['name']}")
        print('    ' + '; '.join(f"{k}: {', '.join(map(str, v))}" for k, v in shown.items()))
        for v, val, imgs in zip(pl['product']['variants'], pl['values'], pl['images']):
            print(f"    SKU {v['vendor_product_sku']} prom {v['prom_id']} ціна {v['price']}"
                  + (f" вісь {val}" if pl['axis'] else '') + f" фото {len(imgs)}")
    print(f'\n{len(plans)} товарів, {sum(len(p["values"]) for p in plans)} SKU — значення розв’язано')
    no_weight = [f'{pl["rel"]} ({v["vendor_product_sku"]})' for pl in plans for v in pl['product']['variants']
                 if not v.get('weight_g')]
    if no_weight:
        print(f'Без ваги {len(no_weight)} SKU (фід Merchant попередить «Не заповнена вага»): ' + ', '.join(no_weight[:8])
              + (' …' if len(no_weight) > 8 else ''))
    if not client:
        return

    host = urllib.parse.urlparse(a.base).netloc.replace(':', '_')
    state_path = os.path.join(UPLOAD_DIR, f'{host}.json')
    state = json.load(open(state_path)) if os.path.exists(state_path) else {}
    vendors = client.call('GET', '/vendors')
    vendors = vendors if isinstance(vendors, list) else vendors.get('items', vendors.get('data', []))
    vendor_ids = {v['name'].lower(): v['_id'] for v in vendors}
    unknown = sorted({pl['product']['vendor'] for pl in plans if pl['product']['vendor'].lower() not in vendor_ids})
    if unknown:
        sys.exit('Немає постачальника на сайті: ' + ', '.join(unknown))
    if a.dry_run:  # read-only: what a real run would do
        create = 0
        for pl in plans:
            cat = cats[pl['slug']]
            there = state.get(pl['rel']) or existing(client, cat, pl['product']['name'])
            create += not there
            status = f'уже є ({there})' if there else \
                ('буде створено чернеткою' + ('' if cat['status'] == 'active' else ' у неопублікованій категорії'))
            print(f'  {pl["rel"]}: {status}')
        print(f'Перевірка без запису: буде створено {create}, уже є {len(plans) - create}. Нічого не записано.')
        return
    images = Images(client)

    for pl in plans:
        rel, p = pl['rel'], pl['product']
        if rel in state:
            print(f'= {rel}: уже створено ({state[rel]})')
            continue
        cat = cats[pl['slug']]
        same = existing(client, cat, p['name'])
        if same:
            state[rel] = same
            os.makedirs(UPLOAD_DIR, exist_ok=True)
            json.dump(state, open(state_path, 'w'), ensure_ascii=False, indent=1)
            print(f'= {rel}: товар з такою назвою вже є ({same}), пропускаю')
            continue
        vendor = vendor_ids[p['vendor'].lower()]
        variants = []
        for v, val, imgs in zip(p['variants'], pl['values'], pl['images']):
            variants.append({'variant_value': val, 'price': float(v['price']), 'stock': 0,
                             'vendor_product_sku': v['vendor_product_sku'], 'prom_id': str(v['prom_id']),
                             'images': images.urls(imgs)} | ({'weight_g': v['weight_g']} if v.get('weight_g') else {}))
        revision = configuration(client, cats, pl['slug'])
        body = {'expected_revision': revision, 'category_id': cat['id'], 'vendor_id': vendor, 'name': p['name'],
                'attributes_v2': pl['attrs'], 'variant_axis': pl['axis'],
                'description': {'html': pl['html'], 'json': quill_delta(pl['html'])}, 'variants': variants}
        res = client.call('POST', '/products/admin/typed-drafts', body, {'Idempotency-Key': str(uuid.uuid4())})
        state[rel] = res['product_id']
        os.makedirs(UPLOAD_DIR, exist_ok=True)
        json.dump(state, open(state_path, 'w'), ensure_ascii=False, indent=1)
        print(f'+ {rel}: {res["product_id"]} (revision {res["revision"]})')
    print(f'Готово: {len(state)} товарів у стані {state_path}')


if __name__ == '__main__':
    try:
        main()
    except ApiError as e:
        sys.exit(f'Помилка API: {e}')
