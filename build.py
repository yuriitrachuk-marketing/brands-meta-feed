"""Читає основний фід, малює картинки з рамкою і пише site/feed.xml з новими image_link."""
import hashlib
import html
import io
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from lxml import etree
from PIL import Image

from render import TEMPLATE_VERSION, brand_key, brand_logo, render

SOURCE = os.environ.get("SOURCE_FEED", "https://brands.com.ua/google.xml")
BASE_URL = os.environ["BASE_URL"].rstrip("/")
SITE = Path(os.environ.get("SITE_DIR", "site"))
KEEP_DAYS = 4          # скільки ще зберігати картинки, яких уже немає у фіді
MIN_SHARE = 0.5        # якщо товарів стало вдвічі менше, ніж минулого разу, не публікуємо
MAX_FAILED = 0.1       # допустима частка картинок, які не вдалося обробити
G = "{http://base.google.com/ns/1.0}"

session = requests.Session()
session.headers["User-Agent"] = "Mozilla/5.0 (compatible; catalog-image-feed/1.0)"


def get(url, tries=4):
    for i in range(tries):
        try:
            r = session.get(url, timeout=60)
            r.raise_for_status()
            return r.content
        except requests.RequestException:
            if i == tries - 1:
                raise
            time.sleep(3 * (i + 1))


def field(item, name):
    for tag in (G + name, name):
        el = item.find(tag)
        if el is not None and (el.text or "").strip():
            return el
    return None


def money(el):
    if el is None:
        return None
    return float(el.text.replace("\xa0", " ").split()[0].replace(",", "."))


def logo_digest(brand):
    logo = brand_logo(brand)
    return hashlib.sha1(logo.tobytes()).hexdigest()[:8] if logo else "text"


def make(job):
    path, src, brand, price, old = job
    if path.exists():
        return None
    try:
        im = render(Image.open(io.BytesIO(get(src))), brand, price, old)
        tmp = path.with_suffix(".tmp")
        im.save(tmp, "JPEG", quality=90, subsampling=0, progressive=True)
        tmp.replace(path)
        return None
    except Exception as e:  # одна погана картинка не зупиняє весь фід
        return f"{src}: {e}"


def write_preview(targets, summary):
    """Сторінка передогляду: усі картки, пошук, фільтр за брендом, посилання на оригінал."""
    cards, brands = [], sorted({t[4] for t in targets})
    e = html.escape
    for _, name, src, title, brand, now, old in targets:
        ok = (SITE / "img" / name).exists()
        cards.append(
            f'<figure data-b="{e(brand)}" data-t="{e(title.lower())}"{"" if ok else " class=bad"}>'
            f'<a href="{e(f"img/{name}" if ok else src)}" target="_blank" rel="noopener">'
            f'<img loading="lazy" width="1200" height="1200" src="{e(f"img/{name}" if ok else src)}" alt=""></a>'
            f'<figcaption>{e(title)}<br><a href="{e(src)}" target="_blank" rel="noopener">оригінал</a></figcaption></figure>')
    options = "".join(f"<option>{e(b)}</option>" for b in brands)
    (SITE / "preview.html").write_text(f"""<!DOCTYPE html>
<html lang="uk"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>Передогляд карток</title><style>
body{{font:15px/1.4 system-ui,sans-serif;margin:0;background:#f3f3f3;color:#111}}
header{{position:sticky;top:0;background:#fff;padding:12px 16px;border-bottom:1px solid #ddd;display:flex;flex-wrap:wrap;gap:10px;align-items:center;z-index:1}}
input,select{{font:inherit;padding:6px 8px}} p{{margin:0;flex-basis:100%;overflow-wrap:anywhere}}
main{{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,300px),1fr));gap:14px;padding:16px}}
figure{{margin:0;background:#fff}} img{{width:100%;height:auto;display:block}} figcaption{{padding:8px 10px}}
.bad{{outline:3px solid #c00}} [hidden]{{display:none}}</style></head><body>
<header><p>{e(summary)}</p><input id="q" type="search" placeholder="Пошук за назвою" aria-label="Пошук за назвою">
<select id="b" aria-label="Бренд"><option value="">Усі бренди</option>{options}</select><a href="feed.xml">feed.xml</a></header>
<main>{"".join(cards)}</main><script>
const q=document.getElementById("q"),b=document.getElementById("b");
const f=()=>document.querySelectorAll("figure").forEach(c=>c.hidden=!(c.dataset.t.includes(q.value.toLowerCase())&&(!b.value||c.dataset.b===b.value)));
q.oninput=f;b.onchange=f;</script></body></html>""")


def main():
    img_dir = SITE / "img"
    img_dir.mkdir(parents=True, exist_ok=True)
    state_file = SITE / "state.json"
    state = json.loads(state_file.read_text()) if state_file.exists() else {"count": 0, "seen": {}}

    root = etree.fromstring(get(SOURCE), etree.XMLParser(strip_cdata=False, resolve_entities=False, huge_tree=True))
    items = root.findall(".//item")
    if not items or len(items) < state["count"] * MIN_SHARE:
        sys.exit(f"У фіді {len(items)} товарів (минулого разу {state['count']}). Не публікую.")

    jobs, targets, no_logo, digests = {}, [], set(), {}
    for item in items:
        img, price = field(item, "image_link"), money(field(item, "price"))
        if img is None or price is None:
            continue
        b = field(item, "brand")
        brand = b.text.strip() if b is not None else ""
        sale = money(field(item, "sale_price"))
        now, old = (sale, price) if sale and sale < price else (price, None)
        src = img.text.strip()
        if brand not in digests:
            digests[brand] = logo_digest(brand)
            if digests[brand] == "text":
                no_logo.add(brand)
        # Назва залежить від фото, ціни й дизайну: щойно щось змінилось, Meta бачить нову адресу
        key = "|".join(map(str, (TEMPLATE_VERSION, src, brand_key(brand), digests[brand], now, old)))
        name = hashlib.sha1(key.encode()).hexdigest()[:20] + ".jpg"
        jobs[name] = (img_dir / name, src, brand, now, old)
        title = field(item, "title")
        targets.append((img, name, src, title.text.strip() if title is not None else "", brand, now, old))

    new = sum(not j[0].exists() for j in jobs.values())
    with ThreadPoolExecutor(4) as pool:
        errors = [e for e in pool.map(make, jobs.values()) if e]
    for e in errors:
        print("ПОМИЛКА", e)
    if len(errors) > len(jobs) * MAX_FAILED:
        sys.exit(f"Не оброблено {len(errors)} з {len(jobs)} картинок. Не публікую.")

    for img, name, *_ in targets:
        if (img_dir / name).exists():  # інакше лишається оригінальне фото
            img.text = f"{BASE_URL}/img/{name}"

    today = int(time.time())
    seen = state["seen"]
    seen.update(dict.fromkeys(jobs, today))
    for f in img_dir.iterdir():
        if today - seen.get(f.name, 0) > KEEP_DAYS * 86400:
            f.unlink()
            seen.pop(f.name, None)

    etree.ElementTree(root).write(str(SITE / "feed.xml"), encoding="utf-8", xml_declaration=True)
    state_file.write_text(json.dumps({"count": len(items), "seen": seen}))
    (SITE / "robots.txt").write_text("User-agent: *\nAllow: /\n")
    summary = (f"Товарів: {len(items)}, картинок: {len(jobs)}, нових: {new}, помилок: {len(errors)}. "
               f"Бренди без логотипа: {', '.join(sorted(no_logo)) or 'немає'}. Фід: {BASE_URL}/feed.xml")
    write_preview(targets, summary + time.strftime(" Оновлено %d.%m.%Y %H:%M UTC", time.gmtime()))
    print(summary)
    if out := os.environ.get("GITHUB_STEP_SUMMARY"):
        Path(out).write_text(summary + "\n")


if __name__ == "__main__":
    main()
