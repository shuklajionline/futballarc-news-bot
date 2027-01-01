"""Shared helpers: paths, config, .env secrets, logging, HTTP, time."""
import json, logging, os, re
from datetime import datetime, timedelta, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

import requests

BOT = Path(__file__).resolve().parent
STUDIO = BOT.parent
STATE = BOT / 'state'
OUT = BOT / 'out'
LOGS = BOT / 'logs'
for d in (STATE, OUT, LOGS):
    d.mkdir(exist_ok=True)

IST = timezone(timedelta(hours=5, minutes=30))
UTC = timezone.utc
UA = 'FootballArcNewsBot/1.0 (small personal football news tool; runs every 30 min)'


def now():
    return datetime.now(UTC)


def load_config():
    return json.loads((BOT / 'config.json').read_text(encoding='utf-8'))


_SECRETS = None


def secret(name):
    """Read a key from news-bot/.env, then toon-studio/.env, then the environment.
    Values are never logged or printed."""
    global _SECRETS
    if _SECRETS is None:
        _SECRETS = {}
        for p in (STUDIO / '.env', BOT / '.env'):  # news-bot/.env wins
            if p.exists():
                for line in p.read_text(encoding='utf-8-sig').splitlines():
                    m = re.match(r'\s*([A-Z0-9_]+)\s*=\s*(.*)\s*$', line)
                    if m and m.group(2):
                        _SECRETS[m.group(1)] = m.group(2).strip().strip('"\'')
    return _SECRETS.get(name) or os.environ.get(name) or ''


class _Redact(logging.Filter):
    def filter(self, record):
        msg = record.getMessage()
        names = ('IG_ACCESS_TOKEN', 'IG_USER_ID', 'GH_SECRETS_TOKEN', 'GITHUB_TOKEN', 'ANTHROPIC_API_KEY',
                 'TELEGRAM_BOT_TOKEN', 'TELEGRAM_CHAT_ID')
        pairs = dict(_SECRETS or {}); pairs.update({n: os.environ[n] for n in names if os.environ.get(n)})
        for k, v in pairs.items():
            if v and len(v) > 6 and v in msg:
                msg = msg.replace(v, f'<{k}>')
        msg = re.sub(r'(access_token=)[^&\s]+', r'\1<hidden>', msg)
        record.msg, record.args = msg, ()
        return True


def get_logger():
    log = logging.getLogger('newsbot')
    if not log.handlers:
        log.setLevel(logging.INFO)
        fmt = logging.Formatter('%(asctime)s %(levelname)s %(message)s')
        fh = RotatingFileHandler(LOGS / 'bot.log', maxBytes=2_000_000, backupCount=5, encoding='utf-8')
        fh.setFormatter(fmt); fh.addFilter(_Redact())
        sh = logging.StreamHandler(); sh.setFormatter(fmt); sh.addFilter(_Redact())
        log.addHandler(fh); log.addHandler(sh)
    return log


SESSION = requests.Session()
SESSION.headers['User-Agent'] = UA


def http_get(url, **kw):
    kw.setdefault('timeout', 25)
    return SESSION.get(url, **kw)


def read_json(path, default):
    p = Path(path)
    if p.exists():
        try:
            return json.loads(p.read_text(encoding='utf-8'))
        except json.JSONDecodeError:
            pass
    return default


def write_json(path, data):
    p = Path(path)
    tmp = p.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding='utf-8')
    tmp.replace(p)


# ---------------------------------------------------------------- shared data
LOG_JSONL = LOGS / 'decisions.jsonl'   # one JSON line per story decision / post / check
MEDIA = BOT / 'media'                  # images that were published (public in the repo)
DAILY = STATE / 'daily'


def log_event(kind, **data):
    """Append one record to logs/decisions.jsonl (no secrets, no personal data)."""
    rec = {'at': now().isoformat(), 'kind': kind, **data}
    with open(LOG_JSONL, 'a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False, default=str) + '\n')


def load_control():
    c = read_json(BOT / 'control.json', {})
    c.setdefault('paused', False); c.setdefault('mode', 'auto')
    c.setdefault('block', {}); c.setdefault('boost', {}); c.setdefault('skip_ids', [])
    return c


def kill_switch():
    """Any ONE of these stops all posting: repo variable PAUSE=true,
    control.json "paused": true, or a file named STOP in news-bot/."""
    if os.environ.get('PAUSE', '').strip().lower() in ('1', 'true', 'yes', 'on'):
        return 'PAUSE variable is true'
    if load_control().get('paused'):
        return 'control.json paused'
    if (BOT / 'STOP').exists():
        return 'STOP file present'
    return None


# ---------------------------------------------------------------- text safety
MOJIBAKE_RE = re.compile('\u00e2\u20ac|\u00c3[\u0080-\u00bf\u2018-\u203a]|\u00e2\u0080|\u00f0\u0178|\u00e2\u009d|\u00c2\u00a0|[\udc80-\udcff]|\ufffd')


def has_mojibake(text):
    return bool(MOJIBAKE_RE.search(text or ''))


def fix_mojibake(text):
    """Repair UTF-8 text that was decoded twice (e.g. 'Itâ€™s' -> 'It\u2019s').
    Returns the repaired text, or None if it can't be repaired safely."""
    if not has_mojibake(text):
        return text
    for enc in ('cp1252', 'latin-1'):
        try:
            fixed = text.encode(enc, errors='strict').decode('utf-8', errors='strict')
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
        if not has_mojibake(fixed):
            return fixed
    return None
