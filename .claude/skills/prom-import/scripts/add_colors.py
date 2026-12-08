"""Add the batch's new colours to the shop's colour dictionary (a colour axis takes only dictionary colours).

    python3 -I add_colors.py <batch_dir> --base http://localhost:9001            # plan, nothing written
    python3 -I add_colors.py <batch_dir> --base http://localhost:9001 --write    # create the missing ones

<batch_dir>/colors.json: [{"name_uk": "Ніжний рожевий", "name_en": "Light Pink", "family": "pink",
"hex_stops": ["#e9bcc4"]}]. family: black white gray red orange yellow green blue purple pink brown gold silver
transparent multicolor. A colour whose Ukrainian or English name the dictionary already has is skipped; on
production --write only after the owner's «так». Shown on the site as «Ніжний рожевий (Light Pink)».
"""
import argparse, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # `-I` leaves the script folder off sys.path
from fillando_api import ApiError, Client


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('batch_dir')
    ap.add_argument('--base', required=True)
    ap.add_argument('--write', action='store_true')
    a = ap.parse_args()
    wanted = json.load(open(os.path.join(a.batch_dir, 'colors.json'), encoding='utf-8'))
    client = Client(a.base)
    client.login()
    have = client.call('GET', '/colors')
    uk = {c['name_uk'].casefold() for c in have}
    en = {c['name_en'].casefold() for c in have}
    todo = []
    for c in wanted:
        if c['name_uk'].casefold() in uk or c['name_en'].casefold() in en:
            print(f'= {c["name_uk"]} ({c["name_en"]}): уже є')
        else:
            todo.append(c)
            print(f'{"+" if a.write else "·"} {c["name_uk"]} ({c["name_en"]}) — {c["family"]} {" ".join(c["hex_stops"])}')
    if not a.write:
        print(f'План: створити {len(todo)}. Нічого не записано; для запису --write (на проді — після «так» власника).')
        return
    for c in todo:
        revision = client.call('GET', '/colors/admin/entries')['revision']
        res = client.write('POST', '/colors/admin/entries', {'expected_revision': revision, 'color': c})
        print(f'  створено {c["name_uk"]} (revision {res.get("revision")})')
    client.save_cookie()


if __name__ == '__main__':
    try:
        main()
    except ApiError as e:
        sys.exit(f'Помилка API: {e}')
