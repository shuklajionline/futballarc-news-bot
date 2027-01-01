"""Step 4b: build the 1080x1350 picture post in the same style as
toon-studio/scripts/ig_news_post.py (same fonts, colours, gradient, stamp, layout).
The drawing code mirrors make() there; that script runs its own three posts on
import, so it is copied here instead of imported."""
import io

from PIL import Image, ImageDraw, ImageFont

from common import http_get

W, H = 1080, 1350
import os
_HERE = os.path.dirname(os.path.abspath(__file__))


def _font(*paths):
    for p in paths:
        if os.path.exists(p):
            return p
    raise FileNotFoundError('font missing: ' + paths[0])


# Windows: Impact + Arial Bold (as in ig_news_post.py). GitHub runner (Linux):
# Anton (OFL, downloaded by the workflow into fonts/) + Liberation Sans Bold.
IMPACT = _font('C:/Windows/Fonts/impact.ttf', os.path.join(_HERE, 'fonts', 'Anton-Regular.ttf'))
BOLD = _font('C:/Windows/Fonts/arialbd.ttf', '/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf',
             os.path.join(_HERE, 'fonts', 'LiberationSans-Bold.ttf'))
WHITE, YEL = (255, 255, 255), (255, 214, 10)
STAMP = {'OFFICIAL': (30, 142, 62), 'RUMOUR': (242, 163, 15), 'FAKE': (200, 16, 46), 'DEAL NOT DONE': (242, 163, 15)}
M = 64


def fit(d, text, size, maxw):
    f = ImageFont.truetype(IMPACT, size)
    while d.textlength(text, font=f) > maxw:
        size -= 2; f = ImageFont.truetype(IMPACT, size)
    return f


def download(url):
    r = http_get(url, timeout=60)
    r.raise_for_status()
    return Image.open(io.BytesIO(r.content)).convert('RGB')


def auto_crop(im):
    """4:5 crop. Wide photos: centre. Tall photos: keep the top (faces sit high)."""
    w, h = im.size
    if w / h > W / H:
        cw = int(h * W / H); x0 = (w - cw) // 2
        return im.crop((x0, 0, x0 + cw, h))
    ch = int(w * H / W); y0 = int(min(h - ch, 0.06 * h))
    return im.crop((0, y0, w, y0 + ch))


def wrap(d, text, font, maxw, max_lines=2):
    words, lines, cur = text.split(), [], ''
    for w in words:
        t = (cur + ' ' + w).strip()
        if d.textlength(t, font=font) <= maxw:
            cur = t
        else:
            lines.append(cur); cur = w
            if len(lines) == max_lines:
                break
    if len(lines) < max_lines and cur:
        lines.append(cur)
    if len(lines) == max_lines and ' '.join(lines) != text:  # shortened: add ellipsis
        while d.textlength(lines[-1] + '\u2026', font=font) > maxw:
            lines[-1] = lines[-1].rsplit(' ', 1)[0]
        lines[-1] = lines[-1].rstrip(',;:') + '\u2026'
    return lines


def text_background():
    """No free photo: dark brand card (no press photo, ever)."""
    im = Image.new('RGB', (W, H), (8, 10, 18))
    d = ImageDraw.Draw(im)
    for y in range(H):  # soft navy glow at the top
        t = max(0.0, 1 - y / 760)
        d.line([(0, y), (W, y)], fill=(int(8 + 22 * t), int(10 + 30 * t), int(18 + 62 * t)))
    for i in range(-H, W, 90):  # thin diagonal stripes
        d.line([(i, 0), (i + H, H)], fill=(18, 22, 38), width=3)
    f = ImageFont.truetype(IMPACT, 300)
    d.text((W // 2, 430), 'NEWS', font=f, fill=(24, 30, 50), anchor='mm')
    d.rectangle((0, 0, 14, H), fill=YEL)
    return im


def make(out, im, stamp, lines, sub, credit):
    im = text_background() if im is None else auto_crop(im).resize((W, H), Image.LANCZOS)
    g = Image.new('L', (1, H))
    for y in range(H):
        t = max(0, (y - 560) / 380)
        g.putpixel((0, y), int(245 * min(1, t)))
    im.paste((8, 10, 18), (0, 0), g.resize((W, H)))
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(IMPACT, 34)
    w = d.textlength('THE FOOTBALL ARC', font=f)
    d.rectangle((M, 56, M + w + 32, 112), fill=(8, 10, 18)); d.rectangle((M, 56, M + 8, 112), fill=YEL)
    d.text((M + 20, 84), 'THE FOOTBALL ARC', font=f, fill=WHITE, anchor='lm')
    fc = ImageFont.truetype(BOLD, 20)
    while credit and d.textlength(credit, font=fc) > W - 2 * M:
        credit = credit[:-2]
    if credit:
        d.text((M, H - 44), credit, font=fc, fill=(170, 175, 185), anchor='ls')
    fs = ImageFont.truetype(BOLD, 34)
    sub_lines = []
    for s in sub:
        sub_lines += wrap(d, s, fs, W - 2 * M, max_lines=2)
    y = H - 92
    for s in reversed(sub_lines):
        d.text((M, y), s, font=fs, fill=WHITE, anchor='ls'); y -= 46
    y -= 14
    for text, col in reversed(lines):
        f = fit(d, text, 150, W - 2 * M)
        b = d.textbbox((M, y), text, font=f, anchor='ls')
        d.text((M - (b[0] - M), y), text, font=f, fill=col, anchor='ls', stroke_width=3, stroke_fill=(8, 10, 18))
        y = b[1] - 22
    f = ImageFont.truetype(IMPACT, 46); w = d.textlength(stamp, font=f)
    d.rectangle((M, y - 74, M + w + 44, y - 4), fill=STAMP[stamp])
    d.text((M + 22, y - 39), stamp, font=f, fill=WHITE, anchor='lm')
    im.save(out, quality=93)
    return out
