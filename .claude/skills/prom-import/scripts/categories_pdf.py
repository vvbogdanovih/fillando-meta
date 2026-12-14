"""The category proposal as a PDF the owner reads before anything is written to the shop.

    <venv>/bin/python -I categories_pdf.py <out.pdf> [file] --base … | --categories-json … [--only slug …]
                                           [--batch tmp/products/<Партія>] [--all]

Compares the registry (default tmp/products/categories.json) with the shop, read-only, exactly as
`apply_categories.py plan` does, and lays out one card per category that is new or gets something added
(`--all`: also the ones that already match): place in the catalogue, SEO copy, Google category,
characteristics, the batch's products that go there, and the tile image — either the file the owner already
put into tmp/products/_category-images/, or the reference photos and the full prompt to generate it.
Needs reportlab (`tmp/.venv-prom-import/bin/pip install reportlab==4.2.5`) and Arial.
"""
import argparse, html, json, os, sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # `-I` leaves the script folder off sys.path
from apply_categories import (SEO_NAMES, check_file, compare, connect, describe_addition, incomplete,
                              load_existing, ordered, select, seo_of)
from fillando_api import CATEGORY_IMAGES, CATEGORY_REFS, PRODUCTS, REGISTRY, ApiError, category_image_file

# The prompt = REF + the category's scene + STYLE. One style for every tile of the shop.
REF = ('Use the attached photo(s) as the exact reference for the product. Recreate the same real object: keep its '
       'true shape, proportions, colours, materials, connectors, screws and the placement of its markings exactly as '
       'in the photo. Do not redesign or simplify it, and do not add parts, cables or components that are not in the '
       'photo. Ignore everything that is not the product itself: seller captions, infographics, watermarks, corner '
       'logos and small inset pictures. Change only the setting, as follows.')
# A product tile may show several products of the category at once (owner, 14.12.2026: «більше фото для референсів, і
# щоб промт робив колаж»): `image.collage: true` in the registry, one reference photo per product, the scene places them.
COLLAGE = ('Each attached photo shows a different real product of this shop category; use every photo as the exact '
           'reference for its product. Recreate each object faithfully: keep its true shape, proportions, colours, '
           'materials, connectors and the placement of its markings exactly as in its photo. Do not redesign, merge or '
           'simplify them, and do not add parts or products that are not in the photos. Ignore everything that is not '
           'the product itself: seller captions, infographics, watermarks, corner logos, packaging text panels and small '
           'inset pictures. Never invent text: brand names, capacities and voltages appear only where they are readable in a photo, spelled exactly; any marking you cannot copy exactly stays blank. Do not add products of other brands. Arrange all the products together in one photograph as a tidy, balanced collage-style group '
           '(slightly overlapping, at different depths, none of them cut off by the frame), placed as follows. Treat the '
           'whole group as the main object.')
# A group tile stands for a whole branch that will grow: no reference photo (it would pull the picture back to the one
# product the batch happens to have), generic items of the branch's expected range instead.
GROUP = ('This image is the tile for a whole shop section, not for one product. No reference photo is used. Show a '
         'small, tidy arrangement of typical items of the section as described below: generic, unbranded items with '
         'no logos or readable markings, none of them copying a specific product. Treat the arrangement as one main '
         'object.')
STYLE = ('Photorealistic studio product photograph, premium modern e-commerce look. Low three-quarter camera angle, '
         '85 mm lens, shallow depth of field: the object in the foreground is perfectly sharp, anything behind it '
         'dissolves into a soft blur. Soft diffused daylight from the upper left, gentle contact shadow and a faint '
         'reflection on a clean matte white surface. Seamless warm off-white background (#F8F5F5) with a very subtle '
         'mint-teal glow on the far side (#19E6B3 at about 10% strength). Calm, airy, minimal. The main object is '
         'large, fills about 75% of the frame and sits in the central square area. It must look like a real photo of '
         'the real product: not an illustration, not CGI-looking, not cartoon. Add no text, captions, logos or '
         'watermarks of your own; no people, no hands. Square image, aspect ratio 1:1, 2048x2048 px.')
TIER = {'researched': 'досліджений', 'quick': 'швидкий'}
KIND = {'string': 'текст', 'number': 'число', 'boolean': 'так / ні', 'enum': 'список'}
INK, MUTE, LINE, TINT, BRAND = '#16202a', '#5b6773', '#d5dbe1', '#f3f6f8', '#153d35'
BADGE = {'new': ('#166534', '#e8f5e9', 'НОВА'), 'extend': ('#174ea6', '#e8f0fe', 'ДОПОВНЕННЯ'),
         'same': ('#526070', '#eef1f4', 'Є НА САЙТІ, БЕЗ ЗМІН'), 'conflict': ('#b42318', '#fdecea', 'РОЗБІЖНОСТІ')}


def refs(slug):
    folder = os.path.join(CATEGORY_REFS, slug)
    return sorted(os.path.join(folder, f) for f in os.listdir(folder)
                  if f.lower().endswith(('.jpg', '.jpeg', '.png', '.webp'))) if os.path.isdir(folder) else []


def build(out, cats, target, batch_rows, show_all, where):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                    TableStyle)

    fonts = '/System/Library/Fonts/Supplemental/'
    for name, file in (('R', 'Arial.ttf'), ('B', 'Arial Bold.ttf'), ('M', 'Courier New.ttf')):
        pdfmetrics.registerFont(TTFont(name, fonts + file))
    pdfmetrics.registerFontFamily('R', normal='R', bold='B', italic='R', boldItalic='B')
    st = lambda name, **kw: ParagraphStyle(name, fontName=kw.pop('font', 'R'),
                                           textColor=colors.HexColor(kw.pop('color', INK)), **kw)
    H1 = st('h1', font='B', fontSize=20, leading=25, spaceAfter=4, color=BRAND)
    H2 = st('h2', font='B', fontSize=14, leading=18, spaceBefore=10, spaceAfter=6, color=BRAND)
    H3 = st('h3', font='B', fontSize=12.5, leading=16, spaceBefore=4, spaceAfter=4)
    P = st('p', fontSize=9.5, leading=13.5, spaceAfter=4)
    SMALL = st('small', fontSize=8.5, leading=11.5, color=MUTE)
    CELL = st('cell', fontSize=8.5, leading=11.5)
    CELLB = st('cellb', font='B', fontSize=8.5, leading=11.5)
    MONO = st('mono', font='M', fontSize=8, leading=10.5)
    WARN = st('warn', fontSize=9, leading=12.5, color='#b42318')
    LI = st('li', fontSize=9.5, leading=13.5, leftIndent=14, bulletIndent=2, spaceAfter=2)
    e = html.escape
    p = lambda text, style=P: Paragraph(text, style)
    code = lambda text: f'<font name="M">{e(str(text))}</font>'
    WIDTH = 174  # mm, frame width

    def table(rows, widths, head=True, fills=()):
        data = [[c if not isinstance(c, str) else Paragraph(c, CELLB if head and r == 0 else CELL)
                 for c in row] for r, row in enumerate(rows)]
        t = Table(data, colWidths=[w * mm for w in widths], repeatRows=1 if head else 0)
        style = [('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor(LINE)), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                 ('TOPPADDING', (0, 0), (-1, -1), 3), ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
                 ('LEFTPADDING', (0, 0), (-1, -1), 4), ('RIGHTPADDING', (0, 0), (-1, -1), 4)]
        if head:
            style.append(('BACKGROUND', (0, 0), (-1, 0), colors.HexColor(TINT)))
        style += [('BACKGROUND', (0, r), (-1, r), colors.HexColor(color)) for r, color in fills]
        t.setStyle(TableStyle(style))
        return t

    def badge(kind):
        ink, tint, text = BADGE[kind]
        return f'<font color="{ink}" backColor="{tint}"><b>&nbsp;{text}&nbsp;</b></font>'

    # ----- what happens to each category -----
    by = {c['slug']: c for c in cats}
    slug_of = {t['id']: slug for slug, t in target.items()}
    state = {}
    for cat in ordered(cats):
        slug = cat['slug']
        if slug not in target:
            state[slug] = ('new', [], [], [])
        else:
            conflicts, additions, notes = compare(cat, target[slug], slug_of)
            state[slug] = ('conflict' if conflicts else 'extend' if additions else 'same', conflicts, additions, notes)
    count = lambda kind: sum(1 for s in state.values() if s[0] == kind)
    shown = [c for c in ordered(cats) if show_all or state[c['slug']][0] != 'same']

    def path_of(cat):
        names, parent = [cat['name']], cat.get('parent')
        while parent:
            names.append(by[parent]['name'] if parent in by else target.get(parent, {}).get('name') or parent)
            parent = by[parent].get('parent') if parent in by else None
        return ' → '.join(reversed(names))

    def depth(cat):
        n, parent = 0, cat.get('parent')
        while parent in by:
            n, parent = n + 1, by[parent].get('parent')
        return n

    need_image = [c for c in shown if state[c['slug']][0] in ('new', 'extend')
                  and not category_image_file(c['slug']) and not (target.get(c['slug']) or {}).get('image')]

    story = [p('Категорії: пропозиція перед записом', H1),
             p(f'{date.today().strftime("%d.%m.%Y")} · порівняно з: {e(where)} · лише читання, на сайт нічого не записано',
               SMALL), Spacer(1, 6),
             table([['Нових категорій', 'Доповнень наявних', 'Без змін', 'Розбіжностей'],
                    [str(count('new')), str(count('extend')), str(count('same')), str(count('conflict'))]],
                   [WIDTH / 4] * 4), Spacer(1, 8)]

    story.append(p('1. Що від вас потрібно', H2))
    todo = ['Перегляньте картки нижче: назви, місце в каталозі, тексти для пошуку, категорію Google і '
            'характеристики. Що не так — напишіть мені, я виправлю файл і зроблю PDF заново.']
    if need_image:
        todo.append(f'Зробіть зображення для {len(need_image)} категорій (розділ 3, промт — у картці) і покладіть файли '
                    f'в теку {code(os.path.relpath(CATEGORY_IMAGES))} з назвою, вказаною в картці.')
    todo.append('Коли все влаштовує, напишіть «так». Лише після цього скрипт створить категорії чернетками; '
                'публікація — окремий крок, теж після вашого «так».')
    story += [Paragraph(t, LI, bulletText=f'{i}.') for i, t in enumerate(todo, 1)]
    lacking = [(c, incomplete(c)) for c in shown if state[c['slug']][0] == 'new' and incomplete(c)]
    if lacking:
        story.append(p('<b>Ще не заповнено</b> (без цього скрипт нову категорію не створить):', WARN))
        story += [Paragraph(f'<b>{e(c["name"])}</b>: {e("; ".join(m))}', LI, bulletText='•') for c, m in lacking]

    story.append(p('2. Дерево категорій', H2))
    rows = [['Категорія', 'Адреса (slug)', 'Тип', 'Стан', 'SKU в партії']]
    fills = []

    def walk(parent):  # depth-first, so that every category sits right under its parent
        for c in cats:
            if (c.get('parent') if c.get('parent') in by else None) == parent:
                yield c
                yield from walk(c['slug'])

    for cat in walk(None):
        kind = state[cat['slug']][0]
        rows.append([('&nbsp;' * 5 * depth(cat)) + ('<b>' if kind != 'same' else '') + e(cat['name']) +
                     ('</b>' if kind != 'same' else ''), code(cat['slug']),
                     'група' if cat['kind'] == 'group' else 'товарна', badge(kind),
                     str(len(batch_rows.get(cat['slug'], []))) if cat['slug'] in batch_rows else ''])
    story.append(table(rows, [64, 44, 18, 34, 14]))

    story += [p('3. Як зробити зображення категорії', H2),
              p('Зображення робиться в ChatGPT або Gemini <b>з реального фото товару</b>: генератор бере предмет із фото '
                'й міняє лише фон, світло та ракурс. Фото-референси лежать у теці '
                f'{code(os.path.relpath(CATEGORY_REFS) + "/<адреса категорії>/")}; у картці вони показані мініатюрами.')]
    steps = ['Відкрийте новий чат (для кожної категорії — окремий).',
             'Прикріпіть фото з картки в тому самому порядку: 01 — це «photo 1», 02 — «photo 2». '
             'Для групової категорії фото не прикріплюйте.',
             'Вставте промт із картки повністю, англійською, нічого не змінюючи.',
             'Якщо предмет вийшов не таким, як на фото, напишіть у тому ж чаті: '
             f'{code("Make the product match the reference photo exactly, keep everything else.")}',
             f'Збережіть результат у {code(os.path.relpath(CATEGORY_IMAGES))} під назвою з картки '
             f'(наприклад {code("avr.png")}). Формат: PNG, JPEG або WebP.']
    story += [Paragraph(t, LI, bulletText=f'{i}.') for i, t in enumerate(steps, 1)]
    story += [p('Вимоги: <b>квадрат 1:1</b>, 2048×2048 px (мінімум 1024×1024); предмет як на фото-референсі; жодних '
                'підписів продавця, інфографіки, водяних знаків чи нового тексту; один стиль для всіх категорій — '
                'теплий білий фон із ледь помітним м’ятним відтінком. Перевірка: зменшіть картинку до розміру нігтя — '
                'предмет має впізнаватись (на сайті плитка 112 px, іконка меню 26 px).', P)]

    story += [PageBreak(), p('4. Картки категорій', H2)]
    for n, cat in enumerate(shown, 1):
        slug, product = cat['slug'], cat['kind'] == 'product'
        kind, conflicts, additions, notes = state[slug]
        site = target.get(slug)
        seo, pipe = seo_of(cat), cat.get('pipeline') or {}
        empty = '<font color="#b42318">не заповнено</font>'
        grey = lambda text: f'<font color="{MUTE}">{text}</font>'
        length = lambda text, best: grey(f' ({len(text)} симв., орієнтир до {best})')
        rows = [('Місце в каталозі', e(path_of(cat))), ('Назва', f'<b>{e(cat["name"])}</b>'),
                ('Адреса (slug)', code(slug)), ('Тип', 'товарна категорія' if product else 'група категорій'),
                ('Title', e(seo['title']) + length(seo['title'], 60) if seo['title'] else empty),
                ('Опис для пошуку', e(seo['description']) + length(seo['description'], 160) if seo['description'] else empty),
                ('H1', e(seo['h1']) if seo['h1'] else empty)]
        for f in ('intro_html', 'bottom_html'):
            if seo[f]:
                rows.append((SEO_NAMES[f].capitalize(), e(seo[f][:600]) + ('…' if len(seo[f]) > 600 else '')))
        if product:
            g = cat.get('google')
            rows += [('Категорія Google', f'{code(g["id"])} — {e(g["path"])}' if g else empty),
                     ('Рівень описів', TIER.get(pipe.get('description_tier')) or empty),
                     ('Вага', 'надбавка на пакування: ' + (f'{pipe["packaging_g"]} г' if pipe.get('packaging_g') is not None
                                                           else 'не задано') + '; типова вага: ' +
                      (f'{pipe["default_weight_g"]} г' if pipe.get('default_weight_g') else 'не задано'))]
        if slug in batch_rows:
            skus = [r['sku'] for r in batch_rows[slug]]
            rows.append(('Товари партії', f'{len(skus)} SKU: ' + e(', '.join(skus[:14])) + (' …' if len(skus) > 14 else '')))
        block = [p(f'{n}. {e(cat["name"])} &nbsp; {badge(kind)}', H3),
                 table([[Paragraph(k, CELLB), v] for k, v in rows], [38, WIDTH - 38], head=False), Spacer(1, 4)]
        if kind == 'extend':
            block.append(p('Скрипт додасть: ' + e('; '.join(describe_addition(a) for a in additions)), CELL))
        for text in conflicts:
            block.append(p('✗ ' + e(text), WARN))
        for text in notes:
            block.append(p('· ' + e(text), SMALL))
        if kind == 'new':
            for text in incomplete(cat):
                block.append(p('! ' + e(text), WARN))
        story.append(KeepTogether(block))

        if product and cat.get('characteristics'):
            new = {a[1]['label'] for a in additions if a[0] == 'characteristic'} if kind == 'extend' else set()
            new_options = {a[1]['label']: a[2] for a in additions if a[0] == 'options'}
            rows, fills = [['Характеристика', 'Тип', 'Одиниця', 'Обов’язкова', 'Фільтр', 'Кілька значень', 'Варіанти списку']], []
            for i, c in enumerate(cat['characteristics'], 1):
                options = '<br/>'.join((f'<b>{e(o)} (нове)</b>' if o in new_options.get(c['label'], []) else e(o))
                                       for o in c.get('options', []))
                rows.append([e(c['label']) + (' <b>(нова)</b>' if c['label'] in new else ''), KIND[c['type']],
                             e(c.get('unit') or ''), 'так' if c.get('required') else '—',
                             'діапазон' if c.get('filter') == 'range' else 'так' if c.get('filter') else '—',
                             'так' if c.get('multiple') else '—', options])
                if c['label'] in new or c['label'] in new_options:
                    fills.append((i, '#e8f0fe'))
            story += [Spacer(1, 4), p('Характеристики', CELLB), Spacer(1, 2),
                      table(rows, [44, 16, 17, 22, 17, 20, 38], fills=fills)]

        # the tile image
        image, photos = category_image_file(slug), (refs(slug) if product else [])
        block = [Spacer(1, 6), p('Зображення плитки — квадрат 1:1', CELLB), Spacer(1, 2)]
        if image:
            block += [Table([[Image(image, 40 * mm, 40 * mm, kind='proportional'),
                              Paragraph(f'Файл є: {code(os.path.relpath(image))}. Скрипт завантажить його разом із '
                                        'категорією.', CELL)]], colWidths=[44 * mm, (WIDTH - 44) * mm])]
        elif site and site.get('image'):
            block.append(p('На сайті зображення вже є; скрипт його не змінює.', CELL))
        else:
            block.append(p(f'Потрібен файл {code(os.path.relpath(os.path.join(CATEGORY_IMAGES, slug + ".png")))} '
                           '(або .jpg / .webp).', CELL))
            if not product:
                block.append(p('Група: фото не прикріплюйте — сцена описує типовий асортимент усієї гілки, '
                               'а не товари цієї партії.', CELL))
            elif photos:
                thumbs = Table([[Image(f, 38 * mm, 38 * mm, kind='proportional') for f in photos[:4]],
                                [Paragraph(f'фото {i} — {code(os.path.basename(f))}', CELL)
                                 for i, f in enumerate(photos[:4], 1)]],
                               colWidths=[42 * mm] * len(photos[:4]), hAlign='LEFT')
                thumbs.setStyle(TableStyle([('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor(LINE)),
                                            ('ALIGN', (0, 0), (-1, -1), 'CENTER'), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE')]))
                block += [p(f'Прикріпіть фото з теки {code(os.path.relpath(os.path.join(CATEGORY_REFS, slug)) + "/")} '
                            'у цьому порядку:', CELL), Spacer(1, 2), thumbs, Spacer(1, 4)]
            else:
                block.append(p('! Фото-референсів для цієї категорії ще немає в '
                               f'{e(os.path.relpath(os.path.join(CATEGORY_REFS, slug)))}/', WARN))
            scene = (cat.get('image') or {}).get('scene')
            if scene:
                block += [p('Промт (вставити повністю):', CELL), Spacer(1, 2),
                          table([[Paragraph(e(f'{(COLLAGE if (cat.get("image") or {}).get("collage") else REF) if product else GROUP} {scene} {STYLE}'), MONO)]], [WIDTH], head=False)]
            else:
                block.append(p('! Сцену для промту ще не описано (image.scene у файлі категорій).', WARN))
        story += [KeepTogether(block), Spacer(1, 14)]

    def footer(canvas, doc):
        canvas.setFont('R', 8)
        canvas.setFillColor(colors.HexColor(MUTE))
        canvas.drawString(18 * mm, 10 * mm, 'Fillando · категорії: пропозиція перед записом')
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, str(doc.page))

    SimpleDocTemplate(out, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                      bottomMargin=18 * mm, title='Fillando: пропозиція категорій').build(
        story, onFirstPage=footer, onLaterPages=footer)
    return len(shown), len(need_image)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('out')
    ap.add_argument('file', nargs='?', default=REGISTRY)
    ap.add_argument('--base')
    ap.add_argument('--categories-json')
    ap.add_argument('--only', nargs='+', metavar='SLUG')
    ap.add_argument('--batch', help='тека партії: показати, які її товари йдуть у кожну категорію')
    ap.add_argument('--all', action='store_true', help='картки й для категорій без змін')
    a = ap.parse_args()
    if bool(a.base) == bool(a.categories_json):
        ap.error('потрібен рівно один із --base і --categories-json')
    out = os.path.abspath(a.out)
    cats = check_file(json.load(open(a.file, encoding='utf-8')))
    batch_rows = {}
    if a.batch:
        for row in json.load(open(os.path.join(a.batch, 'batch.json'), encoding='utf-8'))['rows']:
            if row.get('category'):
                batch_rows.setdefault(row['category'], []).append(row)
    only = a.only or (sorted(batch_rows) if batch_rows else None)
    cats = select(cats, only)
    client, target = connect(a)
    load_existing(client, target, cats)
    os.chdir(os.path.dirname(os.path.dirname(PRODUCTS)))  # paths in the PDF are relative to the meta-repo root
    cards, images = build(out, cats, target, batch_rows, a.all,
                          a.base or f'копія бази ({os.path.basename(a.categories_json)})')
    print(f'{a.out}: карток {cards}, потрібно зображень {images}')


if __name__ == '__main__':
    try:
        main()
    except ApiError as e:
        sys.exit(f'Помилка API: {e}')
