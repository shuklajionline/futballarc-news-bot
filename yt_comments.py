# -*- coding: utf-8 -*-
"""Phase 5: automatic replies to comments on our own YouTube videos (The Football Arc, @TheFootballArc7).

Call once per bot run:  yt_comments.run(cfg, ctrl) -> {checked, replied, held, flagged, skipped, units_used}

Mirrors comments.py (Instagram, phase 4) and reuses its classifier, language detection, text
cleaning, reply checks and comment_templates.py. Only a small adapter lives here: YouTube
facts come from the video title/description (no status label, no player field), so a few
templates that need no label are added below, and links are limited to our own video URLs.

Privacy (the repo is public): author names and channel ids are only used in memory, to skip our
own comments and threads we already answered, and are never written anywhere.
state/yt_comments.json: see DATA_FORMAT.md "YouTube comments (phase 5)".

API: YouTube Data API v3 with an OAuth refresh token (YT_CLIENT_ID, YT_CLIENT_SECRET,
YT_REFRESH_TOKEN), plain `requests`. Quota is counted per Pacific-time day (YouTube resets
at midnight PT); this module never spends more than DAILY_BUDGET units a day.

Never raises: any problem is logged and the bot run carries on.
"""
import json, random, re, string, time
from datetime import datetime, timedelta

import common
import comments as C
import comment_templates as T

log = common.get_logger()
STATE_F = common.STATE / 'yt_comments.json'

CHANNEL_ID = 'UCcTHmbA7cRWcpvnw3nNPs8A'
API = 'https://www.googleapis.com/youtube/v3'
TOKEN_URL = 'https://oauth2.googleapis.com/token'

DEFAULTS = {'enabled': False, 'tone': 'friendly', 'daily_cap': 100, 'hourly_cap': 20, 'per_run_cap': 6,
            'blocked_words': [], 'use_claude': True}
MAX_DAILY_CAP = 100
COMMENT_MAX_AGE = C.COMMENT_MAX_AGE          # 48 h
MAX_PAGES = 4                                # commentThreads pages per run (50 threads each)
SHORT_MAX_SECONDS = 180
DAILY_BUDGET = 7000                          # quota units per Pacific day for this module
QUOTA_FLOOR = 500                            # stop when fewer than this are left
COST = {'threads': 1, 'videos': 1, 'insert': 50, 'moderate': 50}
MODERATE_RUN_CAP = 20
PRIORITY = C.PRIORITY
REPLY_CHANCE = C.REPLY_CHANCE
MAX_REPLY_LEN = C.MAX_REPLY_LEN
# story videos (Big Match, Forgotten Battles, Jasey "The Cliq Arc", which is fiction): light replies only
STORY_RE = getattr(C, 'STORY_RE', None) or re.compile(r'cliq arc|jasey|big match|forgotten battles?', re.I)
YT_LINK_RE = re.compile(r'(?:https?://)?(?:www\.|m\.)?(?:youtu\.be/|youtube\.com/(?:watch\?(?:\S*?&)?v=|shorts/|live/))([A-Za-z0-9_-]{11})')


def video_url(vid):
    return f'https://youtu.be/{vid}'


# =================================================================== errors

class ApiError(RuntimeError):
    """Permanent API error (4xx)."""


class Forbidden(ApiError):
    """403 that is not about quota (no permission, comments disabled, ...)."""


class AuthError(ApiError):
    pass


class TransientError(RuntimeError):
    pass


class QuotaLow(RuntimeError):
    """Our daily budget is (nearly) used up, or Google said quotaExceeded."""


QUOTA_REASONS = {'quotaExceeded', 'dailyLimitExceeded'}
RETRY_REASONS = {'rateLimitExceeded', 'userRateLimitExceeded', 'backendError', 'internalError'}


def _reason(r):
    """Google error reason, e.g. 'quotaExceeded'. Never the message body (could echo input)."""
    try:
        j = r.json()
    except Exception:
        return ''
    e = j.get('error') if isinstance(j, dict) else None
    if isinstance(e, str):  # OAuth token endpoint: {"error": "invalid_grant"}
        return e[:40]
    if isinstance(e, dict):
        errs = e.get('errors') or []
        if errs and isinstance(errs[0], dict) and errs[0].get('reason'):
            return str(errs[0]['reason'])[:40]
        return str(e.get('status') or '')[:40]
    return ''


# =================================================================== quota (Pacific day)

def _nth_sunday(year, month, n):
    d = datetime(year, month, 1)
    d += timedelta(days=(6 - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def pacific_date(at):
    """YouTube's quota day. US DST: 2nd Sunday of March 2:00 PST (10:00 UTC) to
    1st Sunday of November 2:00 PDT (09:00 UTC). No tzdata needed."""
    u = at.astimezone(common.UTC).replace(tzinfo=None)
    start = _nth_sunday(u.year, 3, 2).replace(hour=10)
    end = _nth_sunday(u.year, 11, 1).replace(hour=9)
    off = -7 if start <= u < end else -8
    return (u + timedelta(hours=off)).date().isoformat()


class Meter:
    """Counts units into state['quota'] = {date, units_used} before every API call."""

    def __init__(self, quota, at):
        self.q = quota
        day = pacific_date(at)
        if self.q.get('date') != day:
            self.q.clear(); self.q.update({'date': day, 'units_used': 0})
        self.q.setdefault('units_used', 0)
        self.run_units = 0

    def remaining(self):
        return DAILY_BUDGET - int(self.q.get('units_used') or 0)

    def __call__(self, cost):
        if self.remaining() < QUOTA_FLOOR or cost > self.remaining():
            raise QuotaLow('budget')
        self.q['units_used'] = int(self.q.get('units_used') or 0) + cost
        self.run_units += cost

    def exhausted(self):
        self.q['units_used'] = max(int(self.q.get('units_used') or 0), DAILY_BUDGET)


# =================================================================== API client

class YouTube:
    """Thin client over the YouTube Data API v3. Reads comment threads and videos,
    inserts replies and sets moderation status. Tokens are never logged."""

    def __init__(self, creds, http=None, sleep=time.sleep):
        self._cid, self._csec, self._rtok = creds
        self.http = http or common.SESSION
        self.sleep = sleep
        self._tok, self._exp = None, 0.0
        self.meter = None

    # ---- OAuth
    def _token(self, force=False):
        if self._tok and not force and time.monotonic() < self._exp - 60:
            return self._tok
        try:
            r = self.http.post(TOKEN_URL, data={'client_id': self._cid, 'client_secret': self._csec,
                                                'refresh_token': self._rtok, 'grant_type': 'refresh_token'}, timeout=30)
        except Exception as e:
            raise TransientError(f'token refresh: {type(e).__name__}') from None
        if r.status_code >= 500:
            raise TransientError(f'token refresh: HTTP {r.status_code}')
        if r.status_code != 200:
            raise AuthError(f'token refresh: HTTP {r.status_code} {_reason(r)}'.strip())
        try:
            j = r.json()
        except Exception:
            j = {}
        tok = j.get('access_token')
        if not tok:
            raise AuthError('token refresh: no access token')
        self._tok = tok
        try:
            self._exp = time.monotonic() + int(j.get('expires_in') or 3600)
        except (TypeError, ValueError):
            self._exp = time.monotonic() + 3600
        return tok

    def _call(self, method, path, params=None, body=None, cost=1, retries=0):
        url = f'{API}/{path}'
        last, reauth = None, False
        attempt = 0
        while attempt <= retries:
            if self.meter:
                self.meter(cost)  # every attempt spends quota; raises QuotaLow before any request
            tok = self._token()
            hdr = {'Authorization': 'Bearer ' + tok, 'Accept': 'application/json'}
            try:
                if method == 'GET':
                    r = self.http.get(url, params=params, headers=hdr, timeout=30)
                else:
                    r = self.http.post(url, params=params, json=body, headers=hdr, timeout=30)
            except Exception as e:  # network; never put headers/URL in logs
                last = TransientError(type(e).__name__)
            else:
                if r.status_code < 300:
                    try:
                        return r.json()
                    except Exception:
                        return {}  # 204 No Content (setModerationStatus)
                reason = _reason(r)
                if r.status_code == 401 and not reauth:
                    reauth = True; self._token(force=True); continue  # expired token: refresh once, same attempt
                if reason in QUOTA_REASONS:
                    if self.meter:
                        self.meter.exhausted()
                    raise QuotaLow(reason)
                if r.status_code >= 500 or r.status_code == 429 or reason in RETRY_REASONS:
                    last = TransientError(f'HTTP {r.status_code} {reason}'.strip())
                elif r.status_code == 403:
                    raise Forbidden(f'HTTP 403 {reason}'.strip())
                else:
                    raise ApiError(f'HTTP {r.status_code} {reason}'.strip())
            if attempt < retries:
                self.sleep(5 * (attempt + 1))
            attempt += 1
        raise last

    # ---- endpoints
    def threads(self, channel_id, since=None, max_pages=MAX_PAGES):
        """Newest comment threads on all our videos (order=time), stops at `since`."""
        out, page = [], None
        for _ in range(max_pages):
            p = {'part': 'snippet,replies', 'allThreadsRelatedToChannelId': channel_id, 'order': 'time',
                 'maxResults': 50, 'textFormat': 'plainText'}
            if page:
                p['pageToken'] = page
            r = self._call('GET', 'commentThreads', p, cost=COST['threads'], retries=2)
            items = r.get('items') or []
            out += items
            page = r.get('nextPageToken')
            if not page or not items:
                break
            oldest = C._dt(((items[-1].get('snippet') or {}).get('topLevelComment') or {}).get('snippet', {}).get('publishedAt'))
            if since and oldest and oldest < since:
                break
        return out

    def videos(self, ids):
        out = []
        ids = [i for i in dict.fromkeys(ids) if i]
        for k in range(0, len(ids), 50):
            r = self._call('GET', 'videos', {'part': 'snippet,contentDetails', 'id': ','.join(ids[k:k + 50]),
                                             'maxResults': 50}, cost=COST['videos'], retries=2)
            out += r.get('items') or []
        return out

    def reply(self, parent_id, text):
        # never retried automatically: a timed-out POST may have gone through; next run sees our reply
        r = self._call('POST', 'comments', {'part': 'snippet'},
                       body={'snippet': {'parentId': parent_id, 'textOriginal': text}}, cost=COST['insert'], retries=0)
        return r.get('id')

    def moderate(self, comment_id, status='heldForReview'):
        return self._call('POST', 'comments/setModerationStatus', {'id': comment_id, 'moderationStatus': status},
                          cost=COST['moderate'], retries=1)


def _creds():
    vals = tuple(common.secret(k) for k in ('YT_CLIENT_ID', 'YT_CLIENT_SECRET', 'YT_REFRESH_TOKEN'))
    return vals if all(vals) else None


# =================================================================== video context

DUR_RE = re.compile(r'^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$')


def duration_seconds(iso):
    m = DUR_RE.match(iso or '')
    if not m:
        return None
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


OUTLET_NAMES = ['Fabrizio Romano', 'David Ornstein', 'Sky Sports', 'BBC Sport', 'The Athletic', 'ESPN', 'Marca',
                'Mundo Deportivo', 'Sport.es', 'The Guardian', 'The Telegraph', 'Kicker', 'Bild', "L'Equipe", 'Gazzetta',
                'Di Marzio', 'Florian Plettenberg', 'Sky Germany', 'Reuters', 'Transfermarkt', 'Relevo', 'Cadena SER']
DOMAINS = {'bbc.co.uk': 'BBC', 'bbc.com': 'BBC', 'skysports.com': 'Sky Sports', 'theathletic.com': 'The Athletic',
           'nytimes.com': 'The Athletic', 'espn.com': 'ESPN', 'espn.co.uk': 'ESPN', 'espn.in': 'ESPN', 'marca.com': 'Marca',
           'as.com': 'AS', 'mundodeportivo.com': 'Mundo Deportivo', 'theguardian.com': 'The Guardian',
           'telegraph.co.uk': 'The Telegraph', 'kicker.de': 'Kicker', 'bild.de': 'Bild', 'lequipe.fr': "L'Equipe",
           'gazzetta.it': 'Gazzetta', 'gianlucadimarzio.com': 'Di Marzio', 'reuters.com': 'Reuters',
           'transfermarkt.com': 'Transfermarkt', 'wikipedia.org': 'Wikipedia', 'premierleague.com': 'the Premier League',
           'uefa.com': 'UEFA', 'fifa.com': 'FIFA', 'relevo.com': 'Relevo'}
SRC_LINE_RE = re.compile(r'^\s*(sources?|fuentes?|source|via|according to)\s*:\s*(.+)$', re.I | re.M)
DOMAIN_RE = re.compile(r'https?://([^/\s]+)', re.I)


def _domain_name(host):
    host = host.lower().split(':')[0]
    parts = host.split('.')
    for n in (3, 2):
        d = '.'.join(parts[-n:])
        if d in DOMAINS:
            return DOMAINS[d]
    if len(parts) >= 3 and parts[-2] in ('co', 'ac', 'com', 'org', 'gov'):
        return '.'.join(parts[-3:])
    return '.'.join(parts[-2:])


def sources_named(title, desc):
    """Outlets our own title/description name. Nothing else is ever claimed."""
    text = f'{title or ""}\n{desc or ""}'
    found = []
    for n in OUTLET_NAMES:
        if re.search(r'(?<![\w])' + re.escape(n) + r'(?![\w])', text, re.I):
            found.append(n)
    for m in SRC_LINE_RE.finditer(desc or ''):
        line = m.group(2)
        for h in DOMAIN_RE.findall(line):
            if 'youtu' in h.lower():
                continue
            found.append(_domain_name(h))
        plain = DOMAIN_RE.sub('', line)
        for n in OUTLET_NAMES:
            if n.lower() in plain.lower():
                found.append(n)
    out = []
    for f in found:
        if f and f.lower() not in [o.lower() for o in out]:
            out.append(f)
    if 'Fabrizio Romano' in out and 'Romano' in out:
        out.remove('Romano')
    return out


def video_info(item, channel_id):
    sn, cd = item.get('snippet') or {}, item.get('contentDetails') or {}
    title, desc = sn.get('title') or '', sn.get('description') or ''
    secs = duration_seconds(cd.get('duration'))
    short = ('#shorts' in (title + ' ' + desc).lower()) or (secs is not None and 0 < secs <= SHORT_MAX_SECONDS)
    links = [v for v in dict.fromkeys(YT_LINK_RE.findall(desc)) if v != item.get('id')]
    return {'id': item.get('id'), 'title': title, 'description': desc, 'published': sn.get('publishedAt'),
            'kind': 'short' if short else 'long', 'seconds': secs, 'ours': sn.get('channelId') == channel_id,
            'links': links, 'sources': sources_named(title, desc), 'story': bool(STORY_RE.search(title + '\n' + desc))}


def full_video_link(info, videos):
    """Our own full-video link for a comment asking for it: the video itself if it is long,
    else the first of OUR long videos linked in the Short's description."""
    if not info:
        return None
    if info['kind'] == 'long' and info.get('ours'):
        return video_url(info['id'])
    for v in info.get('links') or []:
        o = videos.get(v)
        if o and o.get('ours') and o['kind'] == 'long':
            return video_url(v)
    return None


def video_facts(info, lang='en', link=None):
    """Everything a reply may say about the video. Keys only present when known."""
    f = {}
    src = (info or {}).get('sources') or []
    if src:
        f['source'] = ' and '.join(src[:2]) if lang == 'en' else (' y ' if lang == 'es' else ' aur ').join(src[:2])
    try:
        d = datetime.fromisoformat(str(info.get('published')).replace('Z', '+00:00')).astimezone(common.IST)
        f['date'] = f'{d.day} {T.ES_MONTHS[d.month - 1]}' if lang == 'es' else f'{d.day} {d:%b}'
    except Exception:
        pass
    if link:
        f['video'] = link
    return f


# =================================================================== templates (adapter)

# Templates that need no status label. Used when comment_templates.py has none that fit
# the facts we have for a YouTube video. Same rules: 1-2 short sentences, no hashtags, no links
# except {video}, no em dashes, no claims beyond the placeholders.
EXTRA = {
    'en': {
        'general': [
            "Good question! Everything we know so far is in the video.",
            "All we have right now is what's in the video. We'll update if anything changes.",
            "Nothing beyond what's in the video yet, we'll post an update when there's more.",
            "Great question. The video covers what's been reported so far, more when we know more.",
            "Going by {source}, what's in the video is the latest we have.",
            "Latest we have is in the video, based on {source}. We'll update if it changes.",
        ],
        'disagreement_nosrc': [
            "Fair to question it. We'll double-check and update if anything's changed.",
            "Totally get it. We'll take another look and correct it if we got something wrong.",
            "Thanks for saying so, we'll recheck it.",
        ],
        'recheck_nosrc': [
            "Thanks for the heads up! We'll check the newer report.",
            "Appreciate it, we'll look into the latest on this.",
            "Good shout, we'll recheck that against the newest reports.",
        ],
        'video_nolink': [
            "The full video is on our channel, have a look at the videos tab.",
            "You'll find the full one on our channel page.",
            "It's up on our channel, check the latest long videos.",
        ],
    },
    'hi': {
        'general': [
            "Achha sawal! Abhi tak jo pata hai, sab video mein hai.",
            "Abhi ke liye jo hai wo video mein hai. Kuch badla toh update karenge.",
            "Video se zyada abhi kuch nahi hai bhai, news aate hi update denge.",
        ],
        'disagreement_nosrc': [
            "Sawal uthana theek hai. Hum dobara check karke update karenge.",
            "Samajh sakte hain, hum ek baar phir dekh lete hain.",
            "Batane ke liye thanks, hum recheck karenge.",
        ],
        'recheck_nosrc': [
            "Thanks bhai! Nayi report check karte hain.",
            "Noted, latest update dekh ke batayenge.",
            "Sahi pakda, hum dobara check karenge.",
        ],
        'video_nolink': [
            "Full video humare channel pe hai, videos tab dekho.",
            "Poora video channel pe mil jayega.",
            "Channel pe long videos mein hai bhai.",
        ],
    },
    'es': {
        'general': [
            "¡Buena pregunta! Todo lo que sabemos por ahora está en el video.",
            "Por ahora lo que tenemos es lo del video. Si cambia algo, actualizamos.",
            "Nada más allá de lo que sale en el video, avisaremos si hay novedades.",
        ],
        'disagreement_nosrc': [
            "Es válido dudar. Lo revisamos y actualizamos si algo cambió.",
            "Te entendemos, lo volvemos a mirar.",
            "Gracias por decirlo, lo revisaremos.",
        ],
        'recheck_nosrc': [
            "¡Gracias por avisar! Revisamos lo nuevo.",
            "Anotado, miramos lo último.",
            "Buena, lo revisamos otra vez.",
        ],
        'video_nolink': [
            "El video completo está en nuestro canal, mira la pestaña de videos.",
            "Lo tienes completo en nuestro canal.",
            "Está en el canal, entre los videos largos.",
        ],
    },
}
FALLBACK = {'question': 'general', 'unknown': 'general', 'disagreement': 'disagreement_nosrc',
            'recheck': 'recheck_nosrc', 'video': 'video_nolink'}
POST_WORD_RE = re.compile(r'\b([Oo]ur|[Tt]his|[Tt]he|[Yy]e|[Ee]ste|[Ee]l)\s+post\b')


def _fields(tpl):
    return {f for _, f, _, _ in string.Formatter().parse(tpl) if f}


def _yt_words(text):
    """Instagram templates say "post"; on YouTube it is a video."""
    t = POST_WORD_RE.sub(lambda m: m.group(1) + ' video', text)
    return re.sub(r'\bPost\b', 'Video', t)  # Hinglish "Post {source} pe based hai"


def sanitize(reply, allowed=None):
    """comments.sanitize, but the only link that may survive is `allowed` (our own video)."""
    r = reply or ''
    if allowed:
        r = r.replace(allowed, '\x01')
    r = r.replace(T.VIDEO_URL, '')
    r = YT_LINK_RE.sub('', r)
    r = C.sanitize(r)
    if allowed:
        r = r.replace('\x01', allowed)
    return r


def reply_ok(reply, allowed=None):
    """comments.reply_ok plus: no link at all except `allowed`."""
    if not reply:
        return False
    rest = reply.replace(allowed, '') if allowed else reply
    if T.VIDEO_URL in rest or YT_LINK_RE.search(rest) or 'http' in rest.lower():
        return False
    return C.reply_ok(rest.strip() or 'ok', {}) and len(reply) <= MAX_REPLY_LEN


def pick_template(lang, tone, kind, facts, recent, rng, at):
    """Like comments.pick_template, over comment_templates.py filtered to the facts we have,
    falling back to EXTRA. Returns (template_id, text) or (None, None)."""
    L = lang if lang in T.TEMPLATES else 'en'
    tone = tone if tone in T.TONES else 'friendly'
    have = set(facts)
    opts = [(f'{L}/{tone}/{kind}/{i}', t) for i, t in enumerate(T.TEMPLATES[L][tone].get(kind, []))
            if _fields(t) <= have]
    if not opts and kind in FALLBACK:
        fb = FALLBACK[kind]
        opts = [(f'yt/{L}/{fb}/{i}', t) for i, t in enumerate(EXTRA[L][fb]) if _fields(t) <= have]
    if not opts:
        return None, None
    cutoff = at - C.TEMPLATE_REUSE
    used = {r['id'] for r in recent if C._dt(r.get('at')) and C._dt(r['at']) > cutoff}
    free = [o for o in opts if o[0] not in used]
    if not free:
        if kind in ('praise', 'joke', 'debate'):
            return None, None  # never copy-paste thanks; just skip
        last = {r['id']: r['at'] for r in recent}
        free = [min(opts, key=lambda o: last.get(o[0], ''))]
    tid, tpl = rng.choice(free)
    return tid, sanitize(_yt_words(tpl.format(**facts)), facts.get('video'))


# =================================================================== Claude (optional)

CLAUDE_SYSTEM = (
    "You write replies to YouTube comments for The Football Arc (@TheFootballArc7), a football channel with transfer "
    "news, football history and story videos. Rules you must follow: reply in the comment's language (English, "
    "Hindi/Hinglish or Spanish; otherwise English). One or two short sentences, sounding like a friendly human fan "
    "running the channel, never corporate. No hashtags, no @mentions, no em dashes, and no links, except that when "
    "full_video_link_allowed is given you may include exactly that link. Never insult, mock or argue; no slurs; nothing "
    "about politics or religion; no medical or legal claims; no personal data; no promises (giveaways, sub-for-sub, "
    "results). Facts come ONLY from video_title and video_description: never claim anything about players, clubs, "
    "fees, dates or contracts beyond them; if the comment asks something they do not cover, say we'll update when "
    "there's news. If someone says the video is fake or wrong, stay calm and name the source the description names, "
    "if any. When video_is_story is true the video is a story (Big Match, Forgotten Battles, or Jasey 'The Cliq Arc', "
    "an original fictional series): talk about it as a story and never present fiction as real events. If the comment is spam, hateful, threatening or harassing, set type to spam or hate and leave reply "
    "empty. If no reply is needed, set skip to true. Answer only with the JSON schema.")


def claude_reply(text, ctype, lang, facts, tone, cfg):
    """Same contract as comments.claude_reply: {type, language, reply, skip} or None.
    Only the cleaned comment text and our own video title/description are sent (no names)."""
    key = common.secret('ANTHROPIC_API_KEY')
    if not key:
        return None
    try:
        import anthropic
    except ImportError:
        return None
    link = facts.get('video')
    info = {'comment': C.clean_excerpt(text, 300), 'rule_based_type': ctype, 'rule_based_language': lang, 'tone': tone,
            'video_kind': facts.get('_kind'), 'video_title': facts.get('_title', '')[:200],
            'video_description': C.URL_RE.sub('', facts.get('_description', ''))[:1500],
            'video_is_story': bool(facts.get('_story')), 'sources_named': facts.get('source'), 'video_date': facts.get('date'), 'full_video_link_allowed': link}
    try:
        client = anthropic.Anthropic(api_key=key)
        resp = client.beta.messages.create(
            model=(cfg.get('caption') or {}).get('model', 'claude-opus-5-6'), max_tokens=1500,
            betas=['server-side-fallback-2026-07-01'], fallbacks='default', system=CLAUDE_SYSTEM,
            output_config={'effort': 'low', 'format': {'type': 'json_schema', 'schema': C.CLAUDE_SCHEMA}},
            messages=[{'role': 'user', 'content': json.dumps(info, ensure_ascii=False)}])
        if resp.stop_reason in ('refusal', 'schema_enforcement_failed', 'max_tokens'):
            return None
        return json.loads(next(b.text for b in resp.content if b.type == 'text'))
    except Exception as e:
        log.warning('yt_comments: Claude call failed (%s), using templates', type(e).__name__)
        return None


# =================================================================== state

def load_state(path):
    s = C.load_state(path)  # {"comments": {id: rec}, "recent_templates": [...], ...}
    q = s.get('quota')
    s['quota'] = q if isinstance(q, dict) else {}
    return s


def save_state(path, s):
    out = {'version': s.get('version', 1),
           'quota': {'date': s['quota'].get('date'), 'units_used': int(s['quota'].get('units_used') or 0)},
           'comments': sorted(s['comments'].values(), key=lambda r: str(r.get('timestamp') or '')),
           'recent_templates': s.get('recent_templates', [])}
    common.write_json(path, out)


def settings(ctrl):
    c = dict(DEFAULTS)
    c.update((ctrl or {}).get('youtube_comments') or {})
    if c.get('tone') not in T.TONES:
        c['tone'] = 'friendly'
    for k in ('daily_cap', 'hourly_cap', 'per_run_cap'):
        try:
            c[k] = max(0, int(c[k]))
        except (TypeError, ValueError):
            c[k] = DEFAULTS[k]
    c['daily_cap'] = min(c['daily_cap'], MAX_DAILY_CAP)
    c['enabled'] = c.get('enabled') is True
    c['blocked_words'] = [str(w) for w in (c.get('blocked_words') or []) if str(w).strip()]
    return c


def _record(state, x, excerpt, reply=None, replied_at=None, held=False, flagged=False, flag_reason=None):
    state['comments'][x['id']] = {'comment_id': x['id'], 'video_id': x['vid'], 'video_kind': x['vkind'],
                                  'timestamp': x['ts'], 'lang': x['lang'], 'type': x['type'], 'text_excerpt': excerpt,
                                  'reply': reply, 'replied_at': replied_at, 'held': held, 'flagged': flagged,
                                  'flag_reason': flag_reason}


def _log(action, x=None, **kw):
    try:
        base = {} if x is None else {'comment_id': x['id'], 'video_id': x['vid'], 'video_kind': x['vkind'],
                                     'lang': x['lang'], 'type': x['type']}
        common.log_event('yt_comment', action=action, **base, **kw)
    except Exception:
        pass


# =================================================================== main

def run(cfg, ctrl=None, client=None, sleep=None, rng=None, clock=None, claude=None, state_path=None, factcheck=None):
    """One pass over recent comments on our videos. Never raises."""
    summary = {'checked': 0, 'replied': 0, 'held': 0, 'flagged': 0, 'skipped': 0, 'units_used': 0}
    try:
        _run(cfg or {}, ctrl if ctrl is not None else common.load_control(), client, sleep or time.sleep,
             rng or random.Random(), clock or common.now, claude, state_path or STATE_F, summary, factcheck)
    except Exception as e:
        log.warning('yt_comments: step failed (%s), skipped this run', type(e).__name__)
        summary['error'] = type(e).__name__
        _log('error', error=type(e).__name__)
    return summary


def _run(cfg, ctrl, client, sleep, rng, clock, claude, state_path, summary, factcheck=None):
    if factcheck is None:
        import factcheck as _fc
        factcheck = _fc.check_claim
    st = settings(ctrl)
    if not st['enabled']:
        summary['off'] = 'disabled in control.json'; return
    ks = common.kill_switch()
    if ks:
        summary['off'] = ks; return
    if client is None:
        creds = _creds()
        if not creds:
            summary['off'] = 'no credentials'; return
        client = YouTube(creds, sleep=sleep)
    channel = ((cfg.get('youtube') or {}).get('channel_id')) or CHANNEL_ID
    at = clock()
    state = load_state(state_path)
    C.prune_state(state, at)
    meter = Meter(state['quota'], at)
    client.meter = meter
    if claude is None:
        use = st.get('use_claude', True) and bool(common.secret('ANTHROPIC_API_KEY'))
        claude = claude_reply if use else (lambda *a, **k: None)
    try:
        _work(cfg, st, client, channel, at, state, state_path, sleep, rng, clock, claude, summary, factcheck)
    except QuotaLow as e:
        summary['stopped'] = 'quota_low'
        log.warning('yt_comments: quota low (%s), stopping for today', e)
        _log('quota_low', units_used=state['quota'].get('units_used'), reason=str(e)[:40])
    except (AuthError, TransientError, ApiError) as e:
        summary['error'] = str(e)[:80]
        log.warning('yt_comments: API problem (%s), skipped this run', str(e)[:80])
        _log('error', error=str(e)[:80])
    finally:
        summary['units_used'] = meter.run_units
        save_state(state_path, state)
    log.info('yt_comments: %s', summary)


def _work(cfg, st, client, channel, at, state, state_path, sleep, rng, clock, claude, summary, factcheck=None):
    started = time.monotonic()
    since = at - COMMENT_MAX_AGE
    threads = client.threads(channel, since=since)

    # ---- pick new top-level comments (author ids are only looked at here, in memory)
    raw = []
    for th in threads or []:
        sn = th.get('snippet') or {}
        top = sn.get('topLevelComment') or {}
        ts_ = top.get('snippet') or {}
        cid, vid, ts = top.get('id'), sn.get('videoId') or ts_.get('videoId'), C._dt(ts_.get('publishedAt'))
        if not cid or not vid or cid in state['comments'] or not ts or at - ts > COMMENT_MAX_AGE:
            continue
        if ((ts_.get('authorChannelId') or {}).get('value')) == channel:
            continue  # our own comment
        summary['checked'] += 1
        reps = (th.get('replies') or {}).get('comments') or []
        if any(((r.get('snippet') or {}).get('authorChannelId') or {}).get('value') == channel for r in reps):
            summary['skipped'] += 1; continue  # we already answered this thread
        if sn.get('canReply') is False:
            summary['skipped'] += 1; continue
        raw.append({'id': cid, 'vid': vid, 'ts': ts_.get('publishedAt'),
                    'text': ts_.get('textDisplay') or ts_.get('textOriginal') or '', 'likes': ts_.get('likeCount') or 0})
    if not raw:
        return

    # ---- video context, cached for this run (1 unit per 50 videos)
    videos = {}
    try:
        for it in client.videos([x['vid'] for x in raw]):
            videos[it.get('id')] = video_info(it, channel)
        linked = [l for v in videos.values() if v['kind'] == 'short' for l in v['links'] if l not in videos]
        if linked:
            for it in client.videos(linked[:50]):
                videos[it.get('id')] = video_info(it, channel)
    except QuotaLow:
        raise
    except Exception as e:
        log.warning('yt_comments: could not read video details (%s)', type(e).__name__)

    cands = []
    for r in raw:
        info = videos.get(r['vid'])
        if info and not info['ours']:
            continue
        ctype, flag, kind = C.classify(r['text'], None, st['blocked_words'])
        obvious = ctype == 'spam' and bool(C.URL_RE.search(r['text'])) and bool(C.SPAM_RE.search(C._plain(r['text'])))
        cands.append({**r, 'info': info, 'vkind': (info or {}).get('kind', 'long'), 'type': ctype, 'flag': flag,
                      'kind': kind, 'lang': C.detect_lang(r['text']), 'obvious': obvious})

    # ---- moderation first: spam and hate are never answered
    mods = 0
    for x in [x for x in cands if x['type'] in ('spam', 'hate')]:
        _moderate(client, state, x, summary, mods < MODERATE_RUN_CAP)
        mods += 1
        save_state(state_path, state)

    # ---- replies: most useful first, long videos before Shorts
    pool = [x for x in cands if x['type'] not in ('spam', 'hate')]
    for x in [x for x in pool if x['type'] == 'tag']:
        _record(state, x, C.clean_excerpt(x['text']))
        _log('skipped', x, reason='only tags someone'); summary['skipped'] += 1
    pool = [x for x in pool if x['type'] != 'tag']
    pool.sort(key=lambda x: (PRIORITY.get(x['type'], 9), 0 if x['vkind'] == 'long' else 1, -x['likes'], str(x['ts'])))

    def replies_since(delta, vid=None):
        return sum(1 for v in state['comments'].values() if v.get('reply') and C._dt(v.get('replied_at'))
                   and at - C._dt(v['replied_at']) <= delta and (vid is None or v.get('video_id') == vid))

    per_video, done, slept, stopped = {}, 0, 0.0, None
    for x in pool:
        vid = x['vid']
        if stopped is None:
            if done >= st['per_run_cap']:
                stopped = 'per_run_cap'
            elif replies_since(timedelta(hours=1)) >= st['hourly_cap']:
                stopped = 'hourly_cap'
            elif replies_since(timedelta(hours=24)) >= st['daily_cap']:
                stopped = 'daily_cap'
            elif time.monotonic() - started > C.RUN_BUDGET:
                stopped = 'time budget'
            elif meter_left(client) < QUOTA_FLOOR + COST['insert']:
                stopped = 'quota_low'
        if stopped:
            if x['flag']:
                _flag_only(state, x, summary)
            summary['skipped'] += 1; continue  # left for a later run (not stored) unless flagged
        if per_video.get(vid, 0) >= C.PER_POST_RUN_CAP or replies_since(timedelta(hours=24), vid) >= C.PER_POST_DAY_CAP:
            if x['flag']:
                _flag_only(state, x, summary)
            summary['skipped'] += 1; continue
        chance = REPLY_CHANCE.get(x['type'])
        if chance is not None and rng.random() > chance:
            _record(state, x, C.clean_excerpt(x['text']))
            _log('skipped', x, reason='not every comment needs a reply')
            summary['skipped'] += 1; save_state(state_path, state); continue

        ctype, kind, lang = x['type'], x['kind'], x['lang']
        rlang = lang if lang in T.LANGS else 'en'
        link = full_video_link(x['info'], videos) if kind == 'video' else None
        facts = video_facts(x['info'], rlang, link)
        if (x['info'] or {}).get('story') and kind in ('question', 'disagreement', 'recheck', 'unknown', 'claim'):
            kind = 'story_skip'  # a story video: templates can't talk about the story itself (Claude may)
        fc = None
        if kind == 'claim':   # a factual claim: answer only with checked data, never a generic line
            try:
                fc = factcheck(x['text'], {**facts, 'caption': ((x['info'] or {}).get('title', '') + '\n' +
                                                              (x['info'] or {}).get('description', ''))[:800]},
                               rlang, st['tone'], cfg)
            except Exception as e:
                log.warning('yt_comments: fact check failed (%s: %s)', type(e).__name__, str(e)[:80])
                fc = None
            if not fc:
                _record(state, x, C.clean_excerpt(x['text']), flagged=True, flag_reason='needs a fact check')
                _log('flagged', x, reason='factual claim, no checked data to answer with')
                summary['flagged'] += 1; summary['skipped'] += 1; save_state(state_path, state); continue
        cl = None
        try:
            cl = None if fc else claude(x['text'], ctype, lang, {**facts, '_title': (x['info'] or {}).get('title', ''),
                                                 '_description': (x['info'] or {}).get('description', ''),
                                                 '_kind': x['vkind'], '_story': (x['info'] or {}).get('story')},
                        st['tone'], cfg)
        except Exception:
            cl = None
        if cl and cl.get('type') in ('spam', 'hate'):
            x.update(type=cl['type'], flag='abusive or threatening' if cl['type'] == 'hate' else None, obvious=False)
            _moderate(client, state, x, summary, mods < MODERATE_RUN_CAP); mods += 1
            save_state(state_path, state); continue
        if cl and cl.get('skip'):
            x['type'] = cl.get('type') if cl.get('type') in PRIORITY else ctype
            _record(state, x, C.clean_excerpt(x['text']))
            _log('skipped', x, reason='Claude: no reply needed')
            summary['skipped'] += 1; save_state(state_path, state); continue
        if cl and cl.get('type') in PRIORITY and cl.get('type') != ctype and kind not in ('video', 'recheck', 'unknown'):
            ctype = kind = cl['type']; x['type'] = ctype
        recent_texts = {v.get('reply') for v in state['comments'].values()
                        if v.get('reply') and C._dt(v.get('replied_at')) and at - C._dt(v['replied_at']) <= C.TEMPLATE_REUSE}
        reply, tpl_id = None, None
        if fc:
            reply = sanitize(fc['reply'], link)
        if not reply and cl and cl.get('reply'):
            cand = sanitize(cl['reply'], link)
            if reply_ok(cand, link) and cand not in recent_texts:
                reply = cand
        if not reply and kind != 'story_skip':
            tpl_id, reply = pick_template(rlang, st['tone'], kind, facts, state['recent_templates'], rng, at)
            if reply and reply in recent_texts and kind in ('praise', 'joke', 'debate'):
                tpl_id, reply = None, None
        if not reply:
            _record(state, x, C.clean_excerpt(x['text']), flagged=bool(x['flag']), flag_reason=x['flag'])
            _log('skipped', x, reason='no fresh template', flagged=bool(x['flag']))
            summary['skipped'] += 1; summary['flagged'] += bool(x['flag'])
            save_state(state_path, state); continue

        if done > 0:  # polite random gap between replies
            gap = rng.uniform(*C.SLEEP_RANGE)
            if slept + gap > C.SLEEP_BUDGET:
                stopped = 'sleep budget'
                if x['flag']:
                    _flag_only(state, x, summary)
                summary['skipped'] += 1; continue
            sleep(gap); slept += gap
        try:
            client.reply(x['id'], reply)
        except QuotaLow:
            raise
        except ApiError as e:  # deleted comment, comments off, no permission: don't try again
            _record(state, x, C.clean_excerpt(x['text']), flagged=bool(x['flag']), flag_reason=x['flag'])
            _log('reply_failed', x, error=str(e)[:120]); summary['skipped'] += 1
            summary['flagged'] += bool(x['flag']); save_state(state_path, state); continue
        except Exception as e:  # network: leave it for the next run
            _log('reply_failed', x, error=type(e).__name__); summary['skipped'] += 1; continue
        now_s = clock().isoformat()
        _record(state, x, C.clean_excerpt(x['text']), reply=reply, replied_at=now_s,
                flagged=bool(x['flag']), flag_reason=x['flag'])
        if tpl_id:
            state['recent_templates'].append({'id': tpl_id, 'at': now_s})
        _log('replied', x, reply=reply, source='factcheck' if fc else ('template' if tpl_id else 'claude'),
             verdict=(fc or {}).get('verdict'),
             flagged=bool(x['flag']), flag_reason=x['flag'])
        summary['replied'] += 1; summary['flagged'] += bool(x['flag'])
        done += 1; per_video[vid] = per_video.get(vid, 0) + 1
        save_state(state_path, state)
    if stopped:
        summary['stopped'] = stopped
        if stopped == 'quota_low':
            _log('quota_low', units_used=state['quota'].get('units_used'), reason='budget')


def meter_left(client):
    m = getattr(client, 'meter', None)
    return m.remaining() if m else DAILY_BUDGET


def _flag_only(state, x, summary):
    """A recheck request we could not answer this run: stored flagged so the owner sees it."""
    _record(state, x, C.clean_excerpt(x['text']), flagged=True, flag_reason=x['flag'])
    _log('flagged', x, flag_reason=x['flag'])
    summary['flagged'] += 1


def _moderate(client, state, x, summary, may):
    """Hate/harassment/threats and spam: never answered. Held for review (obvious spam with a
    link: rejected). If YouTube refuses (403), the comment is only flagged for the owner."""
    hate = x['type'] == 'hate'
    status = 'rejected' if (not hate and x.get('obvious')) else 'heldForReview'
    held = denied = False
    if may:
        try:
            client.moderate(x['id'], status); held = True
        except QuotaLow:
            raise
        except Forbidden as e:
            denied = True
            _log('moderation_denied', x, error=str(e)[:120])
        except Exception as e:
            _log('moderation_failed', x, error=type(e).__name__ if not isinstance(e, ApiError) else str(e)[:120])
    excerpt = '[hidden: abusive]' if hate else '[hidden: spam]'  # abuse/spam text is not republished
    if hate:
        flag = x['flag'] or 'abusive or threatening'
    elif denied:
        flag = 'spam, could not hold for review'
    else:
        flag = None
    if not held and not flag:
        summary['skipped'] += 1
        return  # try again next run
    _record(state, x, excerpt, held=held, flagged=bool(flag), flag_reason=flag)
    _log('held' if held else 'flagged', x, moderation=status if held else None, flagged=bool(flag), flag_reason=flag)
    summary['held'] += held; summary['flagged'] += bool(flag)
