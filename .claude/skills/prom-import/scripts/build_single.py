"""Build single-variant products (one Prom item = one Fillando product) for a batch.

Usage: python3 -I build_single.py <raw_dir> <out_dir> <category>
Data is taken from Prom as is; the description HTML is only cleaned to what the Quill editor keeps.
Photos: <raw_dir>/<prom_id>/NN.jpg → <out_dir>/<folder>/photos/NN.webp (via convert.js, q80).
"""
import glob, html as htmllib, json, os, re, subprocess, sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
raw_dir, out_dir, category = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]

ALLOWED = {"p", "br", "strong", "b", "em", "i", "u", "ul", "ol", "li", "h2", "h3", "a"}


def clean_html(h):
    h = h or ""
    h = re.sub(r"<!--.*?-->", "", h, flags=re.S)
    # keep allowed tags without attributes (href kept for <a>), drop the rest but keep their text
    def tag(m):
        closing, name, attrs = m.group(1), m.group(2).lower(), m.group(3) or ""
        if name not in ALLOWED:
            return " " if name in ("div", "span", "article", "section") else ""
        if name == "a" and not closing:
            href = re.search(r'href="([^"]+)"', attrs)
            return f'<a href="{href.group(1)}">' if href else "<a>"
        if name == "b":
            name = "strong"
        if name == "i":
            name = "em"
        return f"<{closing}{name}>" if name != "br" else "<br>"
    h = re.sub(r"<(/?)([a-zA-Z0-9]+)([^>]*)>", tag, h)
    h = h.replace("&nbsp;", " ").replace(" ", " ")
    h = re.sub(r"[ \t\r\n]+", " ", h)
    h = re.sub(r"\s*(</?(?:p|ul|ol|li|h2|h3)>)\s*", r"\1", h)
    h = re.sub(r"<p>(\s|<br>)*</p>", "", h)
    h = re.sub(r"<(strong|em)>\s*</\1>", "", h)
    return h.strip()


recs = sorted((json.load(open(p)) for p in glob.glob(os.path.join(raw_dir, "*.json"))
               if re.fullmatch(r"\d+\.json", os.path.basename(p))),  # skip rows.json
              key=lambda r: r["n"])
jobs, rows = [], []
# optional: prices from the owner's table, kept for reference only (the price itself comes from Prom)
tp_path = os.path.join(raw_dir, "table_prices.json")
table_prices = json.load(open(tp_path)) if os.path.exists(tp_path) else {}
for r in recs:
    folder = r["sku"].replace("/", "_").replace(" ", "_")
    pdir = os.path.join(out_dir, folder)
    photos = []
    for f in r["jpeg_files"]:
        # resolve against raw_dir: stored paths are not reliable across moves
        src = os.path.join(raw_dir, r["prom_id"], os.path.basename(f))
        name = os.path.basename(f)[:-4] + ".webp"
        jobs.append({"src": src, "dest": os.path.join(pdir, "photos", name)})
        photos.append(f"photos/{name}")
    product = {
        "name": r["name_uk"],
        "category": category,
        "vendor": "NicePrice",
        "description_html": clean_html(r["description_uk"]),
        "attributes": [{"l": a["name"], "v": a["value"]} for a in r["attributes"]],
        "variants": [{
            "v_value": None,
            "price": r["price"],
            "stock": 0,
            "vendor_product_sku": r["sku"],
            "prom_id": r["prom_id"],
            "images": photos,
            "source": {
                "position": r["position"],
                "table_price": table_prices.get(r["prom_id"]),
                "prom_sku": r["sku"],
                "prom_url": r["prom_url"],
                "title": r["name_uk"],
                "description_html": r["description_uk"],
                "attributes": r["attributes"],
                "image_urls": [re.sub(r"_w\d+_h\d+_", "_w1280_h1280_", u) for u in r["image_urls"]],
            },
        }],
    }
    os.makedirs(pdir, exist_ok=True)
    with open(os.path.join(pdir, "product.json"), "w") as f:
        json.dump(product, f, ensure_ascii=False, indent=2)
        f.write("\n")
    rows.append({"n": r["n"], "position": r["position"], "table_sku": r["expected_sku"], "vendor_product_sku": r["sku"],
                 "prom_id": r["prom_id"], "product": folder, "price": r["price"],
                 "table_price": table_prices.get(r["prom_id"]), "photos": len(photos),
                 "status": "ok" if r["sku"] == r["expected_sku"] else "sku_from_prom", "notes": []})

jobs_file = os.path.join(out_dir, ".jobs.json")
json.dump(jobs, open(jobs_file, "w"))
try:
    subprocess.run(["node", os.path.join(TOOLS, "convert.js"), jobs_file], check=True, cwd=TOOLS)
finally:
    os.remove(jobs_file)
with open(os.path.join(out_dir, "index.json"), "w") as f:
    json.dump({"source": "Prom API my.prom.ua/api/v1/products/{id} + сторінка товару (характеристики)", "rows": rows},
              f, ensure_ascii=False, indent=2)
    f.write("\n")
print(len(rows), "products")
