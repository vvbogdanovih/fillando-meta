"""A first draft of categories for a batch, from what Prom says about its products.

    python3 -I propose_categories.py <raw_dir> <batch_dir>    → <batch_dir>/categories.proposed.json

Products are grouped by their Prom category (older raw data without it: one group). For each group the file
lists every Prom characteristic with how many products have it and which values occur, a guessed type, the
existing Fillando categories whose characteristics overlap most, and a `draft` entry in the registry format.

This is raw material, not a decision: Prom's characteristics are the seller's text. Claude turns it into a
proposal (which existing category fits, which characteristics are worth having, which are filters, what is
required), the owner approves it in the batch table, and only then does it go into tmp/products/categories.json.
"""
import glob, json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # `-I` leaves the script folder off sys.path
from fillando_api import REGISTRY

NUMBER = re.compile(r'^\s*(\d+(?:[.,]\d+)?)\s*([^\d\s].*?)?\s*$')


def guess(values, products):
    """→ registry-format characteristic fields guessed from the distinct values."""
    parsed = [NUMBER.match(v) for v in values]
    units = {(m.group(2) or '') for m in parsed if m}
    if all(parsed) and len(units) == 1:
        unit = units.pop()
        return {'type': 'number', **({'unit': unit} if unit else {})}
    if {v.lower() for v in values} <= {'так', 'ні'}:
        return {'type': 'boolean'}
    if len(values) <= 8 and (len(values) < products or products <= 3) and all(len(v) <= 40 for v in values):
        return {'type': 'enum', 'options': sorted(values)}
    return {'type': 'string'}


def main(raw_dir, batch_dir):
    recs = sorted((json.load(open(p, encoding='utf-8')) for p in glob.glob(os.path.join(glob.escape(raw_dir), '*.json'))
                   if re.fullmatch(r'\d+\.json', os.path.basename(p))), key=lambda r: r['n'])
    recs = [r for r in recs if r.get('status') != 'not_found']
    existing = [c for c in json.load(open(REGISTRY, encoding='utf-8'))['categories']
                if c['kind'] == 'product'] if os.path.exists(REGISTRY) else []
    groups = {}
    for r in recs:
        name = (r.get('prom_category') or {}).get('caption') or (r.get('prom_group') or {}).get('name') or '(категорія Prom невідома)'
        groups.setdefault(name, []).append(r)
    out = []
    for name, items in sorted(groups.items(), key=lambda g: -len(g[1])):
        stats = {}
        for r in items:
            for a in r.get('attributes') or []:
                if a.get('value'):
                    stats.setdefault(a['name'], {}).setdefault(a['value'], []).append(r['sku'])
        rows, draft = [], [{'label': 'Виробник', 'type': 'string', 'required': True, 'filter': True, 'semantic': 'brand'}]
        for label, values in sorted(stats.items(), key=lambda s: -sum(len(v) for v in s[1].values())):
            have = sum(len(v) for v in values.values())
            rows.append({'label': label, 'products': f'{have}/{len(items)}',
                         'values': {v: len(skus) for v, skus in sorted(values.items(), key=lambda x: -len(x[1]))}})
            if label != 'Виробник' and have * 2 >= len(items):  # in the draft: what at least half the products have
                draft.append({'label': label, **guess(list(values), have)})
        labels = {s.lower() for s in stats}
        closest = sorted(({'slug': c['slug'], 'name': c['name'],
                           'shared': sorted(ch['label'] for ch in c.get('characteristics', []) if ch['label'].lower() in labels)}
                          for c in existing), key=lambda c: -len(c['shared']))
        out.append({'prom_category': name, 'products': len(items), 'skus': [r['sku'] for r in items],
                    'closest_existing': [c for c in closest if c['shared']][:3],
                    'prom_characteristics': rows,
                    'draft': {'slug': 'TODO', 'name': name, 'kind': 'product', 'parent': 'TODO',
                              'pipeline': {'description_tier': None, 'packaging_g': None, 'default_weight_g': None},
                              'characteristics': draft}})
    os.makedirs(batch_dir, exist_ok=True)
    path = os.path.join(batch_dir, 'categories.proposed.json')
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump({'groups': out}, fh, ensure_ascii=False, indent=1)
        fh.write('\n')
    for g in out:
        near = ', '.join(f'{c["slug"]} ({len(c["shared"])})' for c in g['closest_existing']) or 'немає'
        print(f'{g["prom_category"]}: {g["products"]} товарів, характеристик Prom {len(g["prom_characteristics"])}, '
              f'у чернетці {len(g["draft"]["characteristics"])}; схожі наявні: {near}')
    print(path)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]))
