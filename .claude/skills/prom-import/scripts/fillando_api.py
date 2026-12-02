"""Shared by the prom-import scripts: the Fillando admin API client, categories, typed values.

Scripts run as `python3 -I <script>`; `-I` leaves the script's folder off sys.path, so each script adds it
itself before `import fillando_api`. Login comes from tmp/.fillando-admin.env and is never printed.
"""
import http.cookiejar, json, os, re, sys, urllib.error, urllib.parse, urllib.request, uuid

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', '..'))
PRODUCTS = os.path.join(ROOT, 'tmp', 'products')
UPLOAD_DIR = os.path.join(PRODUCTS, '_upload')
REGISTRY = os.path.join(PRODUCTS, 'categories.json')
CREDENTIALS = os.path.join(ROOT, 'tmp', '.fillando-admin.env')
# Cloudflare in front of api.fillando.com rejects the default `Python-urllib` agent (error 1010).
USER_AGENT = 'fillando-prom-import/1.0'
LOCAL_HOSTS = ('localhost', '127.0.0.1', '::1')


class ApiError(Exception):
    pass


class Client:
    def __init__(self, base):
        self.base = base.rstrip('/')
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.cookie_login = False

    @property
    def jar(self):
        return next(h for h in self.opener.handlers if isinstance(h, urllib.request.HTTPCookieProcessor)).cookiejar

    def call(self, method, path, body=None, headers=None, retry=True):
        data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={'Content-Type': 'application/json', 'Accept': 'application/json',
                                              'User-Agent': USER_AGENT, **(headers or {})})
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

    def write(self, method, path, body):
        """A catalogue mutation: every one carries its own Idempotency-Key."""
        return self.call(method, path, body, {'Idempotency-Key': str(uuid.uuid4())})

    def save_cookie(self):
        """The refresh token is single-use: keep the rotated pair in the credentials file for the next run."""
        if not self.cookie_login:
            return
        value = '; '.join(f'{c.name}={c.value}' for c in self.jar)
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
        host = urllib.parse.urlparse(self.base).hostname
        # The browser cookie belongs to production; a local backend gets the local password account.
        cookie = env.get('FILLANDO_COOKIE') if host not in LOCAL_HOSTS else None
        if cookie:  # an admin signed in with Google: the Cookie header copied from the browser
            self.cookie_login = True
            for part in cookie.split(';'):
                if '=' in part:
                    name, value = part.strip().split('=', 1)
                    self.jar.set_cookie(http.cookiejar.Cookie(0, name, value, None, False, host, False, False, '/',
                                                              True, False, None, False, None, None, {}))
            me = self.call('GET', '/auth/me')
            role = ((me or {}).get('user') or {}).get('role')
            if role != 'ADMIN':
                sys.exit(f'Cookie не дає прав адміністратора (role={role})')
            return
        if not env.get('FILLANDO_EMAIL') or not env.get('FILLANDO_PASSWORD'):
            sys.exit('У файлі логіну немає FILLANDO_EMAIL або FILLANDO_PASSWORD')
        # The login endpoint is rate-limited and every script run is a new process: reuse the session.
        session = os.path.join(ROOT, 'tmp', f'.fillando-session.{urllib.parse.urlparse(self.base).netloc.replace(":", "_")}.json')
        if os.path.exists(session):
            for name, value in json.load(open(session)).items():
                self.jar.set_cookie(http.cookiejar.Cookie(0, name, value, None, False, host, False, False, '/',
                                                          True, False, None, False, None, None, {}))
            try:
                if ((self.call('GET', '/auth/me') or {}).get('user') or {}).get('role') == 'ADMIN':
                    return self._keep(session)
            except ApiError:
                pass
            self.jar.clear()
        user = self.call('POST', '/auth/login', {'email': env['FILLANDO_EMAIL'], 'password': env['FILLANDO_PASSWORD']})
        role = (user or {}).get('user', {}).get('role')
        if role and role != 'ADMIN':
            sys.exit(f'Акаунт не адміністратор (role={role})')
        self._keep(session)

    def _keep(self, session):
        with open(session, 'w') as fh:
            json.dump({c.name: c.value for c in self.jar}, fh)
        os.chmod(session, 0o600)


# ---------- categories of the target shop ----------

CATEGORY_IMAGES = os.path.join(PRODUCTS, '_category-images')
CATEGORY_REFS = os.path.join(PRODUCTS, '_category-refs')
SEO_FIELDS = ('title', 'description', 'h1', 'intro_html', 'bottom_html')


def _entry(item, definitions, content=False):
    """`seo` and `google` are None until `category_content` loads them (a database export has them at once)."""
    return {'id': item['_id'], 'kind': item.get('kind', 'product'), 'name': item.get('name'),
            'parent_id': item.get('parent_id'), 'status': item.get('status', 'active'),
            'order': item.get('order', 0), 'definitions': definitions, 'image': item.get('image') or None,
            'seo': {f: (item.get('seo') or {}).get(f) for f in SEO_FIELDS} if content else None,
            'google': item.get('google_product_category') if content else None, 'content': content}


def category_content(client, cats, slug):
    """Load a category's SEO copy and Google taxonomy node (read-only)."""
    cat = cats[slug]
    if cat['content']:
        return
    cat['seo'] = client.call('GET', f'/categories/{cat["id"]}/admin/seo')['seo']
    if cat['kind'] == 'product':
        cat['google'] = client.call('GET', f'/categories/{cat["id"]}/admin/export')['google_product_category']
    cat['content'] = True


def category_image_file(slug):
    """The tile image the owner put into tmp/products/_category-images/<slug>.<ext>, or None."""
    for ext in ('png', 'jpg', 'jpeg', 'webp'):
        path = os.path.join(CATEGORY_IMAGES, f'{slug}.{ext}')
        if os.path.exists(path):
            return path
    return None


def upload_image(client, entity_type, entity_id, path):
    """Presign → PUT → confirm; returns the public URL."""
    mime = {'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'webp': 'image/webp'}[path.rsplit('.', 1)[1].lower()]
    slot = client.call('POST', '/upload/presign', {'files': [
        {'entityType': entity_type, 'entityId': entity_id, 'contentType': mime}]})['files'][0]
    req = urllib.request.Request(slot['uploadUrl'], data=open(path, 'rb').read(), method='PUT',
                                 headers={'Content-Type': mime})
    with urllib.request.urlopen(req, timeout=120) as res:
        if res.status not in (200, 204):
            raise ApiError(f'S3 PUT {os.path.basename(path)} → {res.status}')
    res = client.call('POST', '/upload/confirm', {'keys': [slot['key']]})
    if res.get('failed'):
        raise ApiError(f'confirm failed: {res["failed"]}')
    return slot['publicUrl']


def tree_page(client):
    """All admin tree items and the catalogue revision they were read at."""
    items, cursor = [], None
    while True:
        q = '?limit=1000' + (f'&cursor={urllib.parse.quote(cursor)}' if cursor else '')
        page = client.call('GET', '/categories/admin/tree' + q)
        items += page['items']
        cursor = page.get('next_cursor')
        if not cursor:
            return items, page['revision']


def categories_online(client):
    """slug → entry; `definitions` stay None until `configuration` loads them."""
    return {item['slug']: _entry(item, None) for item in tree_page(client)[0]}


def configuration(client, cats, slug):
    """Load a category's definitions; returns the catalogue revision."""
    cat = cats[slug]
    conf = client.call('GET', f'/categories/{cat["id"]}/admin/configuration')
    cat['definitions'] = conf['definitions']
    return conf['revision']


def categories_offline(path):
    """Categories exported from a database copy (`db.categories`, ids as strings)."""
    return {c['slug']: _entry(c, c.get('attribute_definitions') or [], True)
            for c in json.load(open(path, encoding='utf-8'))}


# ---------- typed values ----------

def axis_number(text, unit):
    m = re.fullmatch(r'\s*(\d+(?:[.,]\d+)?)\s*(.*?)\s*', str(text))
    if not m or (unit and m.group(2) not in ('', unit)):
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


def can_be_axis(d):
    # the colour is the one text characteristic that may vary: its value is a dictionary colour
    return d['is_required'] and not d['multiple'] and (
        d['value_type'] in ('number', 'enum', 'boolean') or d.get('semantic') == 'color')


def colors_by_name(client):
    """The shop's colour dictionary: Ukrainian name → id (what a colour axis stores)."""
    return {c['name_uk']: c['_id'] for c in client.call('GET', '/colors')}


def resolve(product, cat, colors=None):
    """product.json → (attributes_v2, variant_axis, [variant_value]) with the category's keys."""
    spec = product['fillando']
    defs = {d['label']: d for d in cat['definitions']}
    axis = None
    if spec.get('axis'):
        axis = defs.get(spec['axis'])
        if not axis:
            raise ValueError(f'осі «{spec["axis"]}» немає в категорії')
        if not can_be_axis(axis):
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
            if axis.get('semantic') == 'color':
                if colors is None:
                    raise ValueError('вісь — колір: словник кольорів є лише на живому сервері (--base)')
                if v['v_value'] not in colors:
                    raise ValueError(f'кольору «{v["v_value"]}» немає у словнику сайту')
                variant_values.append(colors[v['v_value']])
            elif axis['value_type'] == 'number':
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
