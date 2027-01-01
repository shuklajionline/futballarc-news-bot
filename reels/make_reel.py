"""1080x1920 news Reel: Pillow draws each frame, ffmpeg (libx264 + AAC) encodes it.

Layers: licensed photo with a slow zoom (or the brand text card when the story
has no licensed photo) -> dark gradient -> brand tag, label stamp (render.STAMP
colours), headline, source line -> burned-in captions from the word timings ->
end card with the follow line for the last seconds. The photo credit stays on
screen the whole time. Text is kept between y=220 and y=1640 so Instagram's
own buttons don't cover it."""
import subprocess, time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import render
from render import BOLD, IMPACT, STAMP, WHITE, YEL

W, H, FPS = 1080, 1920, 30
M = 72
DARK = (8, 10, 18)
ZOOM = 1.10            # the photo ends 10 % closer than it starts
LEAD, TAIL = 0.20, 1.0  # silence before the voice / after it


def _cover(im, w, h, top_bias=True):
    """Crop to w:h. Tall photos keep the upper part (faces sit high)."""
    iw, ih = im.size
    if iw / ih > w / h:
        cw = int(ih * w / h); x0 = (iw - cw) // 2
        im = im.crop((x0, 0, x0 + cw, ih))
    else:
        ch = int(iw * h / w); y0 = int(min(ih - ch, 0.05 * ih)) if top_bias else (ih - ch) // 2
        im = im.crop((0, y0, iw, y0 + ch))
    return im.resize((w, h), Image.LANCZOS)


def background(photo):
    bw, bh = int(W * ZOOM), int(H * ZOOM)
    if photo is not None:
        return _cover(photo.convert('RGB'), bw, bh)
    card = _cover(render.text_background(), bw, bh, top_bias=False)  # brand card, never a press photo
    ImageDraw.Draw(card).rectangle((0, 0, 16, bh), fill=YEL)
    return card


def _wrap(d, text, font, maxw, max_lines=2):
    return render.wrap(d, text, font, maxw, max_lines=max_lines) if text else []


def _fit(d, text, size, maxw, path=IMPACT):
    f = ImageFont.truetype(path, size)
    while d.textlength(text, font=f) > maxw and size > 30:
        size -= 2; f = ImageFont.truetype(path, size)
    return f


def overlay(stamp, head, source_line, credit):
    """Static layer. Returns (RGBA image, y where captions go)."""
    ov = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    g = Image.new('L', (1, H))
    for y in range(H):
        top = max(0.0, 1 - y / 360) * 150
        bot = min(1.0, max(0.0, (y - 700) / 700)) * 235
        g.putpixel((0, y), int(max(top, bot)))
    ov.paste(DARK + (255,), (0, 0), g.resize((W, H)))
    d = ImageDraw.Draw(ov)
    f = ImageFont.truetype(IMPACT, 40)
    tw = d.textlength('THE FOOTBALL ARC', font=f)
    d.rectangle((M, 220, M + tw + 36, 284), fill=DARK); d.rectangle((M, 220, M + 9, 284), fill=YEL)
    d.text((M + 22, 252), 'THE FOOTBALL ARC', font=f, fill=WHITE, anchor='lm')

    y = 860
    fs = ImageFont.truetype(IMPACT, 54); sw = d.textlength(stamp, font=fs)
    d.rectangle((M, y, M + sw + 48, y + 80), fill=STAMP.get(stamp, STAMP['RUMOUR']))
    d.text((M + 24, y + 40), stamp, font=fs, fill=WHITE, anchor='lm')
    y += 80 + 24
    name, action = head
    for text, col, size in ((name, YEL, 150), (action, WHITE, 112)):
        ft = _fit(d, text, size, W - 2 * M)
        b = d.textbbox((0, 0), text, font=ft, anchor='lt')
        d.text((M - b[0], y - b[1]), text, font=ft, fill=col, anchor='lt', stroke_width=4, stroke_fill=DARK)
        y += (b[3] - b[1]) + 22
    if source_line:
        fsrc = ImageFont.truetype(BOLD, 38)
        for line in _wrap(d, source_line, fsrc, W - 2 * M, 1):
            d.text((M, y + 6), line, font=fsrc, fill=(225, 228, 235), anchor='lt'); y += 50
    cap_y = max(y + 60, 1380)
    if credit:
        fc = ImageFont.truetype(BOLD, 26)
        lines = _wrap(d, credit, fc, W - 2 * M, 2)
        cy = 1640 - 34 * len(lines)
        for line in lines:
            d.text((M, cy), line, font=fc, fill=(185, 190, 200), anchor='lt'); cy += 34
    return ov, min(cap_y, 1500)


def end_card(credit):
    ov = Image.new('RGBA', (W, H), DARK + (222,))
    d = ImageDraw.Draw(ov)
    f = ImageFont.truetype(IMPACT, 40)
    tw = d.textlength('THE FOOTBALL ARC', font=f)
    d.rectangle((M, 220, M + tw + 36, 284), fill=DARK); d.rectangle((M, 220, M + 9, 284), fill=YEL)
    d.text((M + 22, 252), 'THE FOOTBALL ARC', font=f, fill=WHITE, anchor='lm')
    d.text((W // 2, 700), 'FOLLOW', font=ImageFont.truetype(IMPACT, 190), fill=YEL, anchor='mm',
           stroke_width=4, stroke_fill=DARK)
    d.text((W // 2, 880), '@futballarc', font=ImageFont.truetype(IMPACT, 120), fill=WHITE, anchor='mm')
    d.text((W // 2, 1030), 'for transfer news:', font=ImageFont.truetype(BOLD, 56), fill=WHITE, anchor='mm')
    fs = ImageFont.truetype(IMPACT, 96)
    real_w, fake_w = d.textlength('REAL', font=fs) + 60, d.textlength('FAKE', font=fs) + 60
    or_w = d.textlength(' or ', font=ImageFont.truetype(BOLD, 56)) + 20
    x = (W - real_w - or_w - fake_w) / 2
    d.rectangle((x, 1110, x + real_w, 1240), fill=STAMP['OFFICIAL'])
    d.text((x + real_w / 2, 1175), 'REAL', font=fs, fill=WHITE, anchor='mm')
    d.text((x + real_w + or_w / 2, 1175), 'or', font=ImageFont.truetype(BOLD, 56), fill=WHITE, anchor='mm')
    x2 = x + real_w + or_w
    d.rectangle((x2, 1110, x2 + fake_w, 1240), fill=STAMP['FAKE'])
    d.text((x2 + fake_w / 2, 1175), 'FAKE', font=fs, fill=WHITE, anchor='mm')
    if credit:
        fc = ImageFont.truetype(BOLD, 26)
        lines = _wrap(d, credit, fc, W - 2 * M, 2)
        cy = 1640 - 34 * len(lines)
        for line in lines:
            d.text((M, cy), line, font=fc, fill=(185, 190, 200), anchor='lt'); cy += 34
    return ov


# ---------------------------------------------------------------- captions

def chunk_words(words, max_words=3, max_chars=18):
    """Group timed words into short caption chunks, breaking at punctuation."""
    chunks, cur = [], []
    for w in words:
        cur.append(w)
        text = ' '.join(x['w'] for x in cur)
        if len(cur) >= max_words or len(text) >= max_chars or w['w'][-1:] in '.?!,:;':
            chunks.append(cur); cur = []
    if cur:
        chunks.append(cur)
    return chunks


def caption_image(chunk, active):
    words = [c['w'].upper() for c in chunk]
    d = ImageDraw.Draw(Image.new('RGB', (1, 1)))
    size = 96
    while True:
        f = ImageFont.truetype(IMPACT, size)
        space = d.textlength(' ', font=f)
        total = sum(d.textlength(w, font=f) for w in words) + space * (len(words) - 1)
        if total <= W - 2 * M or size <= 50:
            break
        size -= 4
    im = Image.new('RGBA', (W, 170), (0, 0, 0, 0))
    dd = ImageDraw.Draw(im)
    x = (W - total) / 2
    for i, w in enumerate(words):
        dd.text((x, 85), w, font=f, fill=YEL if i == active else WHITE, anchor='lm', stroke_width=7, stroke_fill=DARK)
        x += dd.textlength(w, font=f) + space
    return im


# ---------------------------------------------------------------- assembly

def ffmpeg_bin():
    return 'ffmpeg'


def make_reel(out_mp4, cover_jpg, wav, words, duration, stamp, head, source_line='', credit='', photo=None, fps=FPS):
    """Render the Reel. `words` are voice timings (seconds from the start of the WAV).
    Returns {video, cover, seconds, frames, render_seconds}."""
    t0 = time.time()
    out_mp4, cover_jpg = Path(out_mp4), Path(cover_jpg)
    out_mp4.parent.mkdir(parents=True, exist_ok=True); cover_jpg.parent.mkdir(parents=True, exist_ok=True)
    total = round(LEAD + duration + TAIL, 2)
    words = [dict(w, start=w['start'] + LEAD, end=w['end'] + LEAD) for w in words]
    follow_i = max((i for i, w in enumerate(words) if w['w'].lower().strip('.,!?:') == 'follow'), default=None)
    end_t = words[follow_i]['start'] if follow_i is not None else max(0.0, total - 3.0)
    cap_words = words[:follow_i] if follow_i is not None else words
    chunks = chunk_words(cap_words)
    spans = []
    for i, c in enumerate(chunks):
        nxt = chunks[i + 1][0]['start'] if i + 1 < len(chunks) else end_t
        spans.append((c[0]['start'], min(nxt, c[-1]['end'] + 0.6)))

    bg = background(photo)
    ov, cap_y = overlay(stamp, head, source_line, credit)
    if photo is None:  # the card's yellow edge would drift out of frame with the zoom: pin it
        ImageDraw.Draw(ov).rectangle((0, 0, 14, H), fill=YEL + (255,))
    end = end_card(credit)
    bw, bh = bg.size
    n = int(round(total * fps))
    cache = {}

    def frame(i, captions=True):
        t = i / fps
        s = 1 + (ZOOM - 1) * min(1.0, t / max(total, 0.1))          # 1.0 -> 1.10
        cw, ch = bw / s, bh / s
        x0, y0 = (bw - cw) / 2, (bh - ch) * 0.42
        im = bg.resize((W, H), Image.BILINEAR, box=(x0, y0, x0 + cw, y0 + ch)).convert('RGBA')
        if t >= end_t:
            im.alpha_composite(end)
            return im.convert('RGB')
        im.alpha_composite(ov)
        if captions:
            for ci, (a, b) in enumerate(spans):
                if a <= t < b:
                    ch_ = chunks[ci]
                    act = max((k for k, w in enumerate(ch_) if w['start'] <= t), default=0)
                    key = (ci, act)
                    if key not in cache:
                        cache[key] = caption_image(ch_, act)
                    im.alpha_composite(cache[key], (0, cap_y))
                    break
        return im.convert('RGB')

    frame(0, captions=False).save(cover_jpg, quality=90)
    delay = int(LEAD * 1000)
    cmd = [ffmpeg_bin(), '-y', '-loglevel', 'error',
           '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(fps), '-i', '-',
           '-i', str(wav),
           '-filter_complex', f'[1:a]adelay={delay}:all=1,apad,aresample=48000[a]',
           '-map', '0:v', '-map', '[a]', '-t', f'{total:.2f}',
           '-c:v', 'libx264', '-preset', 'medium', '-crf', '23', '-maxrate', '6M', '-bufsize', '12M',
           '-pix_fmt', 'yuv420p', '-profile:v', 'high', '-g', str(fps * 2), '-r', str(fps),
           '-c:a', 'aac', '-b:a', '128k', '-ac', '2', '-ar', '48000',
           '-movflags', '+faststart', str(out_mp4)]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for i in range(n):
            p.stdin.write(frame(i).tobytes())
    finally:
        p.stdin.close()
        rc = p.wait()
    if rc != 0:
        raise RuntimeError(f'ffmpeg failed (exit {rc})')
    return {'video': str(out_mp4), 'cover': str(cover_jpg), 'seconds': total, 'frames': n,
            'render_seconds': round(time.time() - t0, 1)}
