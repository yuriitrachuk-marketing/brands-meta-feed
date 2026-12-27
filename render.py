"""Малює рамку 1200x1200: біла панель ліворуч (лого бренду, доставка, ціна) + фото праворуч."""
import io
from functools import lru_cache
from pathlib import Path

import resvg_py
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

ASSETS = Path(__file__).parent / "assets"
SIZE = 1200
PANEL_W = 400          # ширина білої панелі
RIGHT = 363            # правий край тексту
TEMPLATE_VERSION = "3"  # змінити, коли змінюється дизайн: усі картинки перемалюються

BADGE_COLOR = "#600504"  # колір плашки знижки: фон банера CHRISTMAS SALE
SHIPPING_LINES = ("БЕЗКОШТОВНА", "ДОСТАВКА")
SHIPPING_NOTE = "від 10 000 грн"
LOGO_BOX = (74, 78, 328, 163)  # куди вписується логотип бренду


@lru_cache
def font(size, weight):
    f = ImageFont.truetype(str(ASSETS / "fonts/Montserrat.ttf"), size)
    f.set_variation_by_axes([weight])
    return f


def _trim(im):
    """Обрізає прозорі й білі поля."""
    white = Image.new("RGBA", im.size, "white")
    diff = ImageChops.difference(Image.alpha_composite(white, im).convert("RGB"), white.convert("RGB"))
    return im.crop(diff.convert("L").point(lambda v: 255 if v > 24 else 0).getbbox())


@lru_cache
def load_art(path, width):
    """SVG або PNG -> обрізаний RGBA потрібної ширини."""
    if path.suffix == ".svg":
        im = Image.open(io.BytesIO(bytes(resvg_py.svg_to_bytes(svg_path=str(path), width=width * 6))))
    else:
        im = Image.open(path)
    im = _trim(im.convert("RGBA"))
    return im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)


def brand_key(brand):
    return "-".join((brand or "").lower().split())


def brand_logo(brand):
    for ext in ("svg", "png"):
        p = ASSETS / "logos" / f"{brand_key(brand)}.{ext}"
        if p.exists():
            x0, y0, x1, y1 = LOGO_BOX
            im = load_art(p, x1 - x0)
            if im.height > y1 - y0:
                im = load_art(p, round((x1 - x0) * (y1 - y0) / im.height))
            return im
    return None


def fmt(price):
    """Без копійок, як на сайті: 4408.8 -> 4 409 грн."""
    return f"{int(price + 0.5):,} грн".replace(",", " ")


def _text(d, top, text, size, weight, right=RIGHT, max_w=340):
    """Текст із правим краєм right; top - верх великих літер/цифр. Повертає bbox."""
    f = font(size, weight)
    while d.textlength(text, font=f) > max_w:
        size -= 1
        f = font(size, weight)
    cap = f.getbbox("0", anchor="ls")
    y = top - cap[1]
    b = f.getbbox(text, anchor="ls")
    x = right - b[2]
    d.text((x, y), text, font=f, fill="black", anchor="ls")
    return x + b[0], y + cap[1], right, y


def _plain_background(photo, tolerance=6):
    """Колір фону, якщо всі чотири краї фото однакові (річ не торкається країв), інакше None."""
    w, h = photo.size
    edges = [photo.crop(b) for b in ((0, 0, w, 3), (0, h - 3, w, h), (0, 0, 3, h), (w - 3, 0, w, h))]
    ranges = [e.getextrema() for e in edges]
    lo = [min(r[c][0] for r in ranges) for c in range(3)]
    hi = [max(r[c][1] for r in ranges) for c in range(3)]
    if any(b - a > tolerance for a, b in zip(lo, hi)):
        return None
    return tuple((a + b) // 2 for a, b in zip(lo, hi))


def _discount_badge(d, percent):
    """Плашка зі знижкою над цінами, правий край збігається з ціною."""
    text, f = f"−{percent}%", font(42, 800)
    box = (RIGHT - 150, 586, RIGHT, 644)
    d.rectangle(box, fill=BADGE_COLOR)
    b, digit = f.getbbox(text, anchor="ls"), f.getbbox("0", anchor="ls")
    x = (box[0] + box[2]) / 2 - (b[0] + b[2]) / 2
    y = (box[1] + box[3]) / 2 - (digit[1] + digit[3]) / 2
    d.text((x, y), text, font=f, fill="white", anchor="ls")


def fit_photo(photo):
    photo = ImageOps.exif_transpose(photo)
    if photo.mode in ("RGBA", "LA", "P"):
        photo = photo.convert("RGBA")
        bg = Image.new("RGBA", photo.size, "white")
        photo = Image.alpha_composite(bg, photo)
    photo, box = photo.convert("RGB"), (SIZE - PANEL_W, SIZE)
    bg = _plain_background(photo)
    if bg:  # річ на рівному фоні: показуємо цілком, поля добираємо кольором фону
        return ImageOps.pad(photo, box, Image.LANCZOS, color=bg)
    return ImageOps.fit(photo, box, Image.LANCZOS, centering=(0.5, 0.0))


def render(photo, brand, price, old_price=None):
    im = Image.new("RGB", (SIZE, SIZE), "white")
    im.paste(fit_photo(photo), (PANEL_W, 0))
    d = ImageDraw.Draw(im)

    x0, y0, x1, y1 = LOGO_BOX
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    logo = brand_logo(brand)
    if logo:
        im.paste(logo, (cx - logo.width // 2, cy - logo.height // 2), logo)
    elif brand:
        size = 40
        while d.textlength(brand, font=font(size, 500)) > x1 - x0:
            size -= 1
        d.text((cx, cy), brand, font=font(size, 500), fill="black", anchor="mm")

    truck = load_art(ASSETS / "delivery.svg", 94)
    im.paste(truck, (23, 407), truck)
    _text(d, 385, SHIPPING_LINES[0], 27.6, 330)
    _text(d, 418, SHIPPING_LINES[1], 27.6, 330)
    _text(d, 467, SHIPPING_NOTE, 18, 380)

    if old_price and old_price > price:
        percent = int(100 * (1 - price / old_price) + 0.5)
        if percent >= 1:
            _discount_badge(d, percent)
        l, t, r, b = _text(d, 666, fmt(old_price), 30, 400, right=361)
        d.rectangle((l - 1, 679, r, 680), fill="black")
    _text(d, 716, fmt(price), 47.6, 800)

    shop = load_art(ASSETS / "logos/brands-ua.svg", 263)
    shop = shop.crop((0, 0, shop.width, 32))  # без підпису PREMIUM MARKETPLACE, як на макеті
    im.paste(shop, (68, 1113), shop)
    return im
