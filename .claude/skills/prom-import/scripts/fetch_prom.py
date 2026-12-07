"""Fetch a batch of Prom products: API (name/description/images/sku/price) + product page (attributes).

Usage: python3 -I fetch_prom.py <rows.json> <raw_dir> [prom_id ...]
rows.json: [[n, "position", "table_sku", "prom_id"], ...]
Writes <raw_dir>/<prom_id>.json and <raw_dir>/<prom_id>/NN.jpg (originals, w1280).
API key: PROM_API_KEY from repos/fillando-be/.env.
"""
import json, os, re, subprocess, sys, time

UA = "Mozilla/5.0"
# .claude/skills/prom-import/scripts → meta-repo root
META = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
ENV = os.path.join(META, "repos", "fillando-be", ".env")


def api_key():
    for line in open(ENV):
        if line.startswith("PROM_API_KEY="):
            return line.split("=", 1)[1].strip().strip("\"'")
    sys.exit("PROM_API_KEY not found in " + ENV)


def curl(args):
    return subprocess.run(["curl", "-sSL", "--fail"] + args, check=True, capture_output=True).stdout


def api_product(key, pid):
    return json.loads(curl(["--retry", "2", "--max-time", "60", "-H", f"Authorization: Bearer {key}",
                            f"https://my.prom.ua/api/v1/products/{pid}"]))["product"]


def page_attributes(pid):
    """Attributes are not in the Prom API. Prom redirects any slug to the canonical page."""
    r = subprocess.run(["curl", "-sSL", "-A", UA, "-w", "\n__URL__ %{http_code} %{url_effective}",
                        f"https://prom.ua/ua/p{pid}-x.html"], capture_output=True)
    html, tail = r.stdout.decode("utf-8").rsplit("\n__URL__ ", 1)
    code, url = tail.split(" ", 1)
    if code != "200":
        return None, []
    i = html.index("window.ApolloCacheState")
    state, _ = json.JSONDecoder(strict=False).raw_decode(html[html.index("{", i):])
    rq = state["ROOT_QUERY"]
    key = next(k for k in rq if k.startswith("product(") and f'"id":{pid}' in k and "attributes" in rq[k])
    attrs = []
    for a in rq[key].get("attributes") or []:
        vals = [state.get(v["__ref"], {}) if isinstance(v, dict) and "__ref" in v else v for v in a.get("values") or []]
        texts = [str(v.get("value") or v.get("name") or v.get("title") or "") for v in vals]
        attrs.append({"group": a.get("group"), "name": a.get("name"), "value": ", ".join(t for t in texts if t)})
    return url, attrs


def main():
    rows = [tuple(r) for r in json.load(open(sys.argv[1]))]
    out = sys.argv[2]
    only = set(sys.argv[3:])
    os.makedirs(out, exist_ok=True)
    key = api_key()
    for n, position, sku, pid in rows:
        if only and pid not in only:
            continue
        rec = {"n": n, "position": position, "expected_sku": sku, "prom_id": pid}
        try:
            p = api_product(key, pid)
        except subprocess.CalledProcessError as e:
            # Only curl's exit 22 (an HTTP error under --fail) means Prom answered; anything else (28 = timeout)
            # is a network failure worth a rerun. str(e) would carry the command line, the API key included.
            rec.update(status="not_found" if e.returncode == 22 else "fetch_failed",
                       error=f"curl exit {e.returncode}: {e.stderr.decode('utf-8', 'replace').strip()[:300]}")
        else:
            rec.update({
                "sku": p.get("sku"),
                "name_uk": (p.get("name_multilang") or {}).get("uk") or p.get("name"),
                "description_uk": (p.get("description_multilang") or {}).get("uk") or p.get("description"),
                "price": p.get("price"),
                "currency": p.get("currency"),
                "presence": p.get("presence"),
                "prom_status": p.get("status"),
                # where the seller keeps it on Prom: a hint for the Fillando category, never the answer
                "prom_category": p.get("category"),
                "prom_group": p.get("group"),
                "image_urls": [im["url"] for im in p.get("images") or []],
            })
            rec["status"] = "ok" if rec["sku"] == sku else "sku_differs"
            rec["prom_url"], rec["attributes"] = page_attributes(pid)
            imgdir = os.path.join(out, pid)
            os.makedirs(imgdir, exist_ok=True)
            files = []
            for k, src in enumerate(rec["image_urls"], 1):
                dest = os.path.join(imgdir, f"{k:02d}.jpg")
                curl(["-A", UA, "-o", dest, re.sub(r"_w\d+_h\d+_", "_w1280_h1280_", src)])
                files.append(f"{pid}/{k:02d}.jpg")  # relative to raw_dir
                time.sleep(0.2)
            rec["jpeg_files"] = files
        with open(os.path.join(out, f"{pid}.json"), "w") as f:
            json.dump(rec, f, ensure_ascii=False, indent=2)
        print(n, pid, rec["status"], repr(rec.get("sku")), len(rec.get("image_urls", [])), "img",
              len(rec.get("attributes") or []), "attrs", rec.get("price"), rec.get("prom_status"), flush=True)
        time.sleep(1)


main()
