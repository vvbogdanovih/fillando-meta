"""Upload prepared products (tmp/products/<Партія>/<товар>/product.json) to Fillando as catalog-v2 drafts.

    python3 -I upload_fillando.py --base http://localhost:3000 --dry-run all
    python3 -I upload_fillando.py --base http://localhost:3000 tmp/products/BMS/JK-B2A8S
    python3 -I upload_fillando.py --base https://api.fillando.com all
    python3 -I upload_fillando.py --categories-json cats.json --dry-run all   # offline check, no server

Each product.json needs a `fillando` block: {"category": "<slug>", "axis": "<label>"|null,
"values": {"<characteristic label>": value | [values]}}. Labels and list options are resolved
to definition keys / option ids from the category configuration; anything unknown stops the run
before a single write. Login comes from tmp/.fillando-admin.env (FILLANDO_EMAIL,
FILLANDO_PASSWORD) — never printed. State per host in tmp/products/_upload/<host>.json makes a
re-run skip what is already created; a product found by name in its category is skipped too.
Writes are sequential: every create sends the catalog-wide `expected_revision`.
"""
import argparse, glob, hashlib, html as htmllib, http.cookiejar, json, os, re, secrets, sys, uuid
import urllib.error, urllib.parse, urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..'))
PRODUCTS = os.path.join(ROOT, 'tmp', 'products')
UPLOAD_DIR = os.path.join(PRODUCTS, '_upload')
CREDENTIALS = os.path.join(ROOT, 'tmp', '.fillando-admin.env')
# Cloudflare in front of api.fillando.com rejects the default `Python-urllib` agent (error 1010).
USER_AGENT = 'fillando-prom-import/1.0'


class ApiError(Exception):
    pass


class Client:
    def __init__(self, base):
        self.base = base.rstrip('/')
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, method, path, body=None, headers=None, retry=True):
        data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={'Content-Type': 'application/json', 'Accept': 'application/json', 'User-Agent': USER_AGENT,
                                              **(headers or {})})
        try:
            with self.opener.open(req, timeout=60) as res:
                raw = res.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            if e.code == 401 and retry and path not in ('/auth/login', '/auth/refresh'):
                self.call('POST', '/auth/refresh', retry=False)
                self.save_cookie()
                return self.call(method, path, body, headers, retry=False)
            text = e.read().decode('utf-8', 'replace')
            try:
                payload = json.loads(text)
            except ValueError:
                payload = text[:500]
            raise ApiError(f'{method} {path} → {e.code}: {json.dumps(payload, ensure_ascii=False)[:1500]}')

    def save_cookie(self):
        """The refresh token is single-use: keep the rotated pair in the credentials file for the next run."""
        if not getattr(self, 'cookie_login', False):
            return
        jar = next(h for h in self.opener.handlers if isinstance(h, urllib.request.HTTPCookieProcessor)).cookiejar
        value = '; '.join(f'{c.name}={c.value}' for c in jar)
        lines = open(CREDENTIALS, encoding='utf-8').read().splitlines()
        lines = [f'FILLANDO_COOKIE={value}' if l.startswith('FILLANDO_COOKIE=') else l for l in lines]
        with open(CREDENTIALS, 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(lines) + '\n')

    def login(self):
        env = {}
        if not os.path.exists(CREDENTIALS):
            sys.exit(f'Немає {CREDENTIALS}: створіть файл з рядками FILLANDO_EMAIL=… і FILLANDO_PASSWORD=…')
        for line in open(CREDENTIALS, encoding='utf-8'):
            if '=' in line and not line.lstrip().startswith('#'):
                k, v = line.split('=', 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
        cookie = env.get('FILLANDO_COOKIE')
        if cookie:  # an admin signed in with Google: the Cookie header copied from the browser
            self.cookie_login = True
            host = urllib.parse.urlparse(self.base).hostname
            jar = next(h for h in self.opener.handlers if isinstance(h, urllib.request.HTTPCookieProcessor)).cookiejar
            for part in cookie.split(';'):
                if '=' in part:
                    name, value = part.strip().split('=', 1)
                    jar.set_cookie(http.cookiejar.Cookie(0, name, value, None, False, host, False, False, '/', True,
                                                         False, None, False, None, None, {}))
            me = self.call('GET', '/auth/me')
            role = ((me or {}).get('user') or {}).get('role')
            if role != 'ADMIN':
                sys.exit(f'Cookie не дає прав адміністратора (role={role})')
            return
        if not env.get('FILLANDO_EMAIL') or not env.get('FILLANDO_PASSWORD'):
            sys.exit('У файлі логіну немає FILLANDO_EMAIL або FILLANDO_PASSWORD')
        user = self.call('POST', '/auth/login', {'email': env['FILLANDO_EMAIL'], 'password': env['FILLANDO_PASSWORD']})
        role = (user or {}).get('user', {}).get('role')
        if role and role != 'ADMIN':
            sys.exit(f'Акаунт не адміністратор (role={role})')


# ---------- categories and values ----------

def categories_online(client):
    """slug → {id, definitions} from the admin tree + each category's configuration."""
    by_slug, cursor = {}, None
    while True:
        q = '?limit=1000' + (f'&cursor={urllib.parse.quote(cursor)}' if cursor else '')
        page = client.call('GET', '/categories/admin/tree' + q)
        for item in page['items']:
            by_slug[item['slug']] = {'id': item['_id'], 'kind': item['kind'], 'definitions': None}
        cursor = page.get('next_cursor')
        if not cursor:
            return by_slug


def configuration(client, cats, slug):
    cat = cats[slug]
    conf = client.call('GET', f'/categories/{cat["id"]}/admin/configuration')
    cat['definitions'] = conf['definitions']
    return conf['revision']


def categories_offline(path):
    return {c['slug']: {'id': c['_id'], 'kind': c['kind'], 'definitions': c.get('attribute_definitions') or []}
            for c in json.load(open(path))}


def axis_number(text, unit):
    m = re.fullmatch(r'\s*(\d+(?:[.,]\d+)?)\s*(.*?)\s*', str(text))
    if not m or (unit and m.group(2) != unit):
        raise ValueError(f'значення осі «{text}» не є числом з одиницею «{unit}»')
    n = float(m.group(1).replace(',', '.'))
    return int(n) if n.is_integer() else n


def typed_value(d, value):
    label = d['label']
    if d['value_type'] == 'enum':
        options = {o['label']: o['id'] for o in d['options']}
        if value not in options:
            raise ValueError(f'«{label}»: варіанта «{value}» немає в категорії (є: {", ".join(options)})')
        return options[value]
    if d['value_type'] == 'number':
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f'«{label}»: потрібне число, а не {value!r}')
        return value
    if d['value_type'] == 'boolean':
        if not isinstance(value, bool):
            raise ValueError(f'«{label}»: потрібно true/false, а не {value!r}')
        return value
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'«{label}»: потрібен непорожній текст')
    return value.strip()


def resolve(product, cat):
    """product.json → (attributes_v2, variant_axis, [variant_value]) with the category's keys."""
    spec = product['fillando']
    defs = {d['label']: d for d in cat['definitions']}
    axis = None
    if spec.get('axis'):
        axis = defs.get(spec['axis'])
        if not axis:
            raise ValueError(f'осі «{spec["axis"]}» немає в категорії')
        if not axis['is_required'] or axis['multiple'] or axis['value_type'] not in ('number', 'enum', 'boolean'):
            raise ValueError(f'«{axis["label"]}» не може бути віссю варіантів')
    attrs = []
    for label, value in spec['values'].items():
        d = defs.get(label)
        if not d:
            raise ValueError(f'характеристики «{label}» немає в категорії (є: {", ".join(defs)})')
        if axis and d['key'] == axis['key']:
            raise ValueError(f'«{label}» — вісь, її значення задають варіанти')
        values = value if isinstance(value, list) else [value]
        if len(values) > 1 and not d['multiple']:
            raise ValueError(f'«{label}» приймає одне значення')
        attrs += [{'k': d['key'], 'v': typed_value(d, v)} for v in values]
    have = {a['k'] for a in attrs}
    missing = [d['label'] for d in cat['definitions']
               if d['is_required'] and d['key'] not in have and not (axis and d['key'] == axis['key'])]
    if missing:
        raise ValueError(f'не заповнені обов’язкові: {", ".join(missing)}')
    if axis:
        variant_values = []
        for v in product['variants']:
            if axis['value_type'] == 'number':
                variant_values.append(axis_number(v['v_value'], axis.get('unit')))
            else:
                variant_values.append(typed_value(axis, v['v_value']))
        if len(set(map(str, variant_values))) != len(variant_values):
            raise ValueError('значення осі повторюються')
    else:
        if len(product['variants']) != 1:
            raise ValueError('без осі має бути рівно один варіант')
        variant_values = [None]
    return attrs, ({'key': axis['key']} if axis else None), variant_values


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
            for (f, rel, sha), slot in zip(todo, slots):
                req = urllib.request.Request(slot['uploadUrl'], data=open(f, 'rb').read(), method='PUT',
                                             headers={'Content-Type': 'image/webp'})
                with urllib.request.urlopen(req, timeout=120) as res:
                    if res.status not in (200, 204):
                        raise ApiError(f'S3 PUT {rel} → {res.status}')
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
    return [os.path.abspath(a.rstrip('/')) for a in args]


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

    dirs = product_dirs(a.dirs)
    plans = []
    for d in dirs:  # resolve everything before the first write
        rel = os.path.relpath(d, PRODUCTS)
        p = json.load(open(os.path.join(d, 'product.json')))
        slug = p.get('fillando', {}).get('category')
        if slug not in cats:
            sys.exit(f'{rel}: категорії «{slug}» немає')
        if cats[slug]['definitions'] is None:
            configuration(client, cats, slug)
        try:
            attrs, axis, values = resolve(p, cats[slug])
        except ValueError as e:
            sys.exit(f'{rel}: {e}')
        images = [[os.path.join(d, i) for i in v['images']] for v in p['variants']]
        for group in images:
            for f in group:
                if not os.path.exists(f):
                    sys.exit(f'{rel}: немає фото {f}')
        html = open(os.path.join(d, 'description.html'), encoding='utf-8').read().strip()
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
    if a.dry_run:
        return

    host = urllib.parse.urlparse(a.base).netloc.replace(':', '_')
    state_path = os.path.join(UPLOAD_DIR, f'{host}.json')
    state = json.load(open(state_path)) if os.path.exists(state_path) else {}
    vendors = client.call('GET', '/vendors')
    vendors = vendors if isinstance(vendors, list) else vendors.get('items', vendors.get('data', []))
    vendor_ids = {v['name'].lower(): v['_id'] for v in vendors}
    images = Images(client)

    for pl in plans:
        rel, p = pl['rel'], pl['product']
        if rel in state:
            print(f'= {rel}: уже створено ({state[rel]})')
            continue
        cat = cats[pl['slug']]
        found = client.call('GET', f'/products/admin/typed-drafts?category_id={cat["id"]}&q='
                            + urllib.parse.quote(p['name'][:100]))
        same = [i for i in found['items'] if i['name'] == p['name']]
        if same:
            state[rel] = same[0]['id']
            print(f'= {rel}: товар з такою назвою вже є ({same[0]["id"]}), пропускаю')
            continue
        vendor = vendor_ids.get(p['vendor'].lower())
        if not vendor:
            sys.exit(f'Постачальника «{p["vendor"]}» немає')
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
