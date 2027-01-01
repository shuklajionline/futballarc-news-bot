"""Step 6a: one-tap approval.
- Telegram (phone): the bot sends each post with Approve / Reject buttons. Only
  taps from YOUR chat id count.
- Local page (PC): `python bot.py review` opens http://127.0.0.1:8765 with the
  same buttons.
- Command line: `python bot.py approve <id>` / `reject <id>`."""
import html, json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import requests

from common import BOT, STATE, get_logger, now, read_json, secret, write_json

log = get_logger()
QUEUE_F = STATE / 'queue.json'
TG_F = STATE / 'telegram.json'


def load_queue():
    return read_json(QUEUE_F, {})


def save_queue(q):
    write_json(QUEUE_F, q)


def set_status(qid, status, by):
    q = load_queue()
    if qid not in q:
        return False
    if q[qid]['status'] != 'pending':
        return False
    q[qid]['status'] = status
    q[qid]['decided_by'] = by
    q[qid]['decided_at'] = now().isoformat()
    save_queue(q)
    log.info('post %s %s via %s', qid, status, by)
    return True


# ---------------------------------------------------------------- Telegram

def _tg(method, **kw):
    tok = secret('TELEGRAM_BOT_TOKEN')
    r = requests.post(f'https://api.telegram.org/bot{tok}/{method}', timeout=40, **kw)
    r.raise_for_status()
    return r.json()['result']


def telegram_ready(cfg):
    return cfg['approval'].get('telegram') and secret('TELEGRAM_BOT_TOKEN') and secret('TELEGRAM_CHAT_ID')


def send_for_approval(item, cfg):
    if not telegram_ready(cfg):
        return
    chat = secret('TELEGRAM_CHAT_ID')
    text = (f"{item['status_label']} \u00b7 score {item['score']}\n{item['check']}\n\n{item['caption']}")[:1020]
    kb = {'inline_keyboard': [[{'text': '\u2705 Approve', 'callback_data': f"ok:{item['id']}"},
                               {'text': '\u274c Reject', 'callback_data': f"no:{item['id']}"}]]}
    with open(BOT / item['image'], 'rb') as f:
        res = _tg('sendPhoto', data={'chat_id': chat, 'caption': text, 'reply_markup': json.dumps(kb)}, files={'photo': f})
    item['tg_message_id'] = res['message_id']
    log.info('sent %s to Telegram for approval', item['id'])


def poll_telegram(cfg):
    """Read button taps since the last run and apply them."""
    if not telegram_ready(cfg):
        return
    st = read_json(TG_F, {'offset': 0})
    chat = str(secret('TELEGRAM_CHAT_ID'))
    try:
        ups = _tg('getUpdates', data={'offset': st['offset'], 'timeout': 0, 'allowed_updates': json.dumps(['callback_query'])})
    except Exception as e:
        log.warning('telegram poll failed: %s', type(e).__name__); return
    for u in ups:
        st['offset'] = u['update_id'] + 1
        cb = u.get('callback_query')
        if not cb:
            continue
        if str(cb['from']['id']) != chat:  # only the owner may approve
            _tg('answerCallbackQuery', data={'callback_query_id': cb['id'], 'text': 'Not allowed'}); continue
        act, qid = cb['data'].split(':', 1)
        ok = set_status(qid, 'approved' if act == 'ok' else 'rejected', 'telegram')
        _tg('answerCallbackQuery', data={'callback_query_id': cb['id'],
                                         'text': ('Approved \u2705' if act == 'ok' else 'Rejected') if ok else 'Already decided'})
    write_json(TG_F, st)


def notify(text, cfg):
    if telegram_ready(cfg):
        try:
            _tg('sendMessage', data={'chat_id': secret('TELEGRAM_CHAT_ID'), 'text': text[:4000]})
        except Exception as e:
            log.warning('telegram notify failed: %s', type(e).__name__)


# ---------------------------------------------------------------- local page

PAGE = """<!doctype html><meta charset=utf-8><title>News bot review</title>
<style>body{font:15px system-ui;background:#0b0d14;color:#eee;margin:24px}.c{display:flex;gap:20px;margin:0 0 28px;background:#151926;padding:16px;border-radius:12px}
img{width:300px;border-radius:8px}pre{white-space:pre-wrap;max-width:560px}button{font-size:16px;padding:10px 18px;margin-right:8px;border:0;border-radius:8px;cursor:pointer}
.ok{background:#1e8e3e;color:#fff}.no{background:#c8102e;color:#fff}.s{color:#ffd60a}</style><h1>Posts waiting for you</h1>{body}"""


def _card(k, v):
    btn = (f"<form method=post action='/decide'><input type=hidden name=id value='{k}'>"
           f"<button class=ok name=a value=ok>Approve</button><button class=no name=a value=no>Reject</button></form>") if v['status'] == 'pending' else ''
    return (f"<div class=c><img src='/img/{k}'><div><div class=s>{html.escape(v['status'].upper())} \u00b7 {html.escape(v['status_label'])} \u00b7 score {v['score']}"
            f"{' \u00b7 slot ' + v['slot'][:16] if v.get('slot') else ''}</div><p>{html.escape(v['check'])}</p><pre>{html.escape(v['caption'])}</pre>{btn}</div></div>")


class _H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype='text/html; charset=utf-8'):
        self.send_response(code); self.send_header('Content-Type', ctype); self.end_headers()
        self.wfile.write(body if isinstance(body, bytes) else body.encode())

    def do_GET(self):
        q = load_queue()
        if self.path.startswith('/img/'):
            k = self.path[5:]
            if k in q and (BOT / q[k]['image']).exists():
                return self._send(200, (BOT / q[k]['image']).read_bytes(), 'image/jpeg')
            return self._send(404, 'no')
        order = sorted(q.items(), key=lambda kv: (kv[1]['status'] != 'pending', kv[1]['created']), reverse=False)
        body = ''.join(_card(k, v) for k, v in order[:30]) or '<p>Nothing in the queue.</p>'
        self._send(200, PAGE.replace('{body}', body))

    def do_POST(self):
        n = int(self.headers.get('Content-Length', 0))
        f = parse_qs(self.rfile.read(n).decode())
        qid, a = f.get('id', [''])[0], f.get('a', [''])[0]
        set_status(qid, 'approved' if a == 'ok' else 'rejected', 'local page')
        self.send_response(303); self.send_header('Location', '/'); self.end_headers()


def serve(cfg):
    port = cfg['approval'].get('local_review_port', 8765)
    srv = ThreadingHTTPServer(('127.0.0.1', port), _H)  # localhost only
    print(f'Review page: http://127.0.0.1:{port}  (Ctrl+C to stop)')
    srv.serve_forever()
