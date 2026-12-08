"""Build the batch's products from its table: one folder per product, single SKU or with variants.

    python3 -I build_batch.py <raw_dir> <batch_dir>

Reads <batch_dir>/batch.json (batch_table.py): rows that share `product` become one product whose SKUs
differ by the axis. Writes <batch_dir>/<product>/product.json and converts the photos:
<raw_dir>/<prom_id>/NN.jpg → photos/NN.webp (one SKU) or photos/<sku>/NN.webp (several), WebP q80 via convert.js.
The name is the Prom name for a single SKU; a product with variants needs `product_name` on its rows — the
shared part of the names, without what differs between the SKUs (the shop appends the axis value itself).
`description.html` and `research.md` in the product folder are never touched. Rows with `existing_product` add SKUs
to a product on the site: their folder needs no name and no description. When the table has no errors the
`fillando` block and weights are written at once (the same as `batch_table.py apply`).
"""
import json, os, re, subprocess, sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS)  # `-I` leaves the script folder off sys.path
import batch_table

ALLOWED = {"p", "br", "strong", "b", "em", "i", "u", "ul", "ol", "li", "h2", "h3", "a"}


def clean_html(h):
    """Prom's description cut down to what the Quill editor keeps — a starting point, not the final text."""
    h = re.sub(r"<!--.*?-->", "", h or "", flags=re.S)

    def tag(m):
        closing, name, attrs = m.group(1), m.group(2).lower(), m.group(3) or ""
        if name not in ALLOWED:
            return " " if name in ("div", "span", "article", "section") else ""
        if name == "a" and not closing:
            href = re.search(r'href="([^"]+)"', attrs)
            return f'<a href="{href.group(1)}">' if href else "<a>"
        name = {"b": "strong", "i": "em"}.get(name, name)
        return f"<{closing}{name}>" if name != "br" else "<br>"

    h = re.sub(r"<(/?)([a-zA-Z0-9]+)([^>]*)>", tag, h)
    h = h.replace("&nbsp;", " ").replace(" ", " ")
    h = re.sub(r"[ \t\r\n]+", " ", h)
    h = re.sub(r"\s*(</?(?:p|ul|ol|li|h2|h3)>)\s*", r"\1", h)
    h = re.sub(r"<p>(\s|<br>)*</p>", "", h)
    h = re.sub(r"<(strong|em)>\s*</\1>", "", h)
    return h.strip()


def main(raw_dir, batch_dir):
    batch = batch_table.load(batch_dir)
    products = {}
    for row in batch["rows"]:
        products.setdefault(row["product"], []).append(row)
    jobs, problems, built = [], [], 0
    for name, rows in sorted(products.items()):
        if re.search(r"[/\\]", name) or name.startswith((".", "_")):
            problems.append(f"{name}: назва теки товару не може містити «/» чи починатися з «.» або «_»")
            continue
        title = next((r["product_name"] for r in rows if r.get("product_name")), None)
        if not title and rows[0].get("existing_product"):  # the site keeps the product's own name
            title = f'(наявний товар {rows[0]["existing_product"]})'
        if not title and len(rows) > 1:
            problems.append(f"{name}: {len(rows)} SKU — задайте спільну назву товару в product_name")
            continue
        raws = []
        for row in rows:
            path = os.path.join(raw_dir, f'{row["prom_id"]}.json')
            if not os.path.exists(path):
                problems.append(f'{name}: немає сирих даних {row["prom_id"]}.json')
                break
            raws.append(json.load(open(path, encoding="utf-8")))
        else:
            pdir, variants = os.path.join(batch_dir, name), []
            for row, r in zip(rows, raws):
                sub = "" if len(rows) == 1 else batch_table.folder(row["sku"]) + "/"
                photos = []
                for f in r.get("jpeg_files") or []:
                    base = os.path.basename(f)
                    if base[:-4] in (row.get("skip_photos") or []):  # the owner's decision: not this product
                        continue
                    rel = f"photos/{sub}{base[:-4]}.webp"
                    src, dest = os.path.join(raw_dir, row["prom_id"], base), os.path.join(pdir, rel)
                    if not os.path.exists(src):
                        problems.append(f"{name}: немає фото {src}")
                    elif not os.path.exists(dest) or os.path.getmtime(dest) < os.path.getmtime(src):
                        jobs.append({"src": src, "dest": dest})
                    photos.append(rel)
                variants.append({
                    "v_value": row.get("axis_value") if row.get("axis") else None, "price": r["price"], "stock": 0,
                    "vendor_product_sku": row["sku"], "prom_id": row["prom_id"], "images": photos,
                    "source": {"position": r["position"], "prom_sku": r["sku"], "prom_url": r.get("prom_url"),
                               "title": r["name_uk"], "description_html": r.get("description_uk"),
                               "attributes": r.get("attributes") or [],
                               "image_urls": [re.sub(r"_w\d+_h\d+_", "_w1280_h1280_", u) for u in r.get("image_urls") or []]}})
            os.makedirs(pdir, exist_ok=True)
            with open(os.path.join(pdir, "product.json"), "w", encoding="utf-8") as fh:
                json.dump({"name": title or raws[0]["name_uk"], "vendor": "NicePrice",
                           "description_html": clean_html(raws[0].get("description_uk")), "variants": variants},
                          fh, ensure_ascii=False, indent=2)
                fh.write("\n")
            built += 1
    if jobs:
        jobs_file = os.path.join(batch_dir, ".jobs.json")
        json.dump(jobs, open(jobs_file, "w"))
        try:
            subprocess.run(["node", os.path.join(TOOLS, "convert.js"), jobs_file], check=True, cwd=TOOLS)
        finally:
            os.remove(jobs_file)
    stale = sorted(d for d in os.listdir(batch_dir) if d not in products and not d.startswith((".", "_"))
                   and os.path.exists(os.path.join(batch_dir, d, "product.json")))
    print(f"{built} товарів зібрано ({sum(len(r) for r in products.values())} SKU), фото сконвертовано: {len(jobs)}")
    if stale:
        print("Теки товарів, яких уже немає в таблиці (видаліть руками, якщо вони зайві): " + ", ".join(stale))
    if problems:
        sys.exit("Не зібрано:\n  " + "\n  ".join(problems))
    if any(i["kind"] == "error" for i in batch_table.review(batch, batch_table.registry())):
        print("У таблиці є помилки (batch_table.py check): блок fillando і вагу не записано")
    else:
        batch_table.apply(batch_dir)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]))
