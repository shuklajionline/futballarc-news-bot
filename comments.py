# -*- coding: utf-8 -*-
"""Phase 4: automatic replies to comments on our own Instagram posts.

Call once per bot run:  comments.run(cfg, ctrl) -> {checked, replied, hidden, flagged, skipped}

Privacy (the repo is public): usernames are only used in memory to skip our own
account and never written anywhere. state/comments.json keeps only comment_id,
media_id, timestamp, lang, type, a short cleaned text_excerpt, our reply, replied_at,
hidden, flagged, flag_reason. See DATA_FORMAT.md "Comments (phase 4)".

Never raises: any problem is logged and the run carries on without comments.
"""
import json, random, re, time, unicodedata
from datetime import datetime, timedelta

import common
import comment_templates as T

log = common.get_logger()
COMMENTS_F = common.STATE / 'comments.json'
POSTS_F = common.STATE / 'posts.json'

DEFAULTS = {'enabled': True, 'tone': 'friendly', 'daily_cap': 150, 'hourly_cap': 30, 'per_run_cap': 8,
            'blocked_words': [], 'use_claude': True}
POST_MAX_AGE = timedelta(days=7)
COMMENT_MAX_AGE = timedelta(hours=48)
CATCHUP_MAX_AGE = timedelta(days=30)   # one-time catch-up window, until a run finishes without hitting a cap
MEDIA_MAX_AGE = timedelta(days=60)     # posts/Reels older than this are not checked
STORY_RE = re.compile(r'cliq arc|jasey|big match|forgotten battles?', re.I)
KEEP_STATE = timedelta(days=30)
TEMPLATE_REUSE = timedelta(hours=24)
PER_POST_RUN_CAP = 3          # don't reply to every comment on a big post
PER_POST_DAY_CAP = 15
HIDE_RUN_CAP = 25
SLEEP_RANGE = (20, 90)
SLEEP_BUDGET = 360            # seconds of sleeping per run, keeps the Actions job well under 12 min
RUN_BUDGET = 540              # wall-clock seconds for the whole comments step
REPLY_CHANCE = {'praise': 0.7, 'joke': 0.4}
PRIORITY = {'question': 0, 'disagreement': 1, 'debate': 2, 'praise': 3, 'joke': 4}
TYPES = ('question', 'debate', 'praise', 'disagreement', 'joke', 'spam', 'hate', 'tag')
RETRY_CODES = {1, 2, 4, 17, 32, 341, 613}
MAX_REPLY_LEN = 220


# =================================================================== Graph client

class GraphError(RuntimeError):
    """Permanent API error (4xx). Transient ones are retried, then raised as TransientError."""


class TransientError(RuntimeError):
    pass


class Graph:
    """Thin wrapper over the official Graph API, reusing publish.py's helpers.
    Only reads comments, posts replies and hides comments."""

    def __init__(self, cfg, sleep=time.sleep):
        import publish  # lazy: keeps tests free of network setup
        self._publish, self.sleep = publish, sleep
        self.base = publish._base(cfg)
        self.tok, self.uid = publish._creds()
        self._username = None

    def _call(self, method, path, params, retries):
        url = f'{self.base}/{path}'
        last = None
        for attempt in range(retries + 1):
            try:
                if method == 'GET':
                    r = common.SESSION.get(url, params={**params, 'access_token': self.tok}, timeout=30)
                else:
                    r = common.SESSION.post(url, data={**params, 'access_token': self.tok}, timeout=30)
            except Exception as e:  # network problem; never put the URL (token) in logs
                last = TransientError(type(e).__name__)
            else:
                code = None
                if r.status_code >= 400:
                    try:
                        code = (r.json().get('error') or {}).get('code')
                    except ValueError:
                        pass
                if r.status_code < 400:
                    return r.json()
                if r.status_code >= 500 or r.status_code == 429 or code in RETRY_CODES:
                    last = TransientError(f'HTTP {r.status_code} code {code}')
                else:
                    try:
                        self._publish._check(r)
                    except Exception as e:
                        raise GraphError(str(e)[:200]) from None
                    raise GraphError(f'HTTP {r.status_code}')
            if attempt < retries:
                self.sleep(5 * (attempt + 1))
        raise last

    def username(self):
        if self._username is None:
            self._username = (self._call('GET', self.uid, {'fields': 'username'}, 2).get('username') or '').lower()
        return self._username

    def comments(self, media_id):
        out, after = [], None
        for _ in range(3):  # at most 150 comments per post per run
            p = {'fields': 'id,text,timestamp,username,like_count,replies{id,username}', 'limit': 50}
            if after:
                p['after'] = after
            r = self._call('GET', f'{media_id}/comments', p, 2)
            out += r.get('data') or []
            after = ((r.get('paging') or {}).get('cursors') or {}).get('after')
            if not after or not (r.get('paging') or {}).get('next'):
                break
        return out

    def media(self, max_pages=4):
        """All recent posts and Reels on the account (newest first), up to 100."""
        out, after = [], None
        for _ in range(max_pages):
            p = {'fields': 'id,caption,media_type,timestamp,permalink,comments_count', 'limit': 25}
            if after:
                p['after'] = after
            r = self._call('GET', f'{self.uid}/media', p, 2)
            out += r.get('data') or []
            after = ((r.get('paging') or {}).get('cursors') or {}).get('after')
            if not after or not (r.get('paging') or {}).get('next'):
                break
        return out

    def reply(self, comment_id, message):
        # no automatic retry: a POST that timed out may have gone through. Next run sees our
        # reply in replies{username} and will not reply again.
        return self._call('POST', f'{comment_id}/replies', {'message': message}, 0).get('id')

    def hide(self, comment_id):
        return self._call('POST', comment_id, {'hide': 'true'}, 1)


# =================================================================== text helpers

URL_RE = re.compile(r'(https?://\S+|www\.\S+|\b[\w-]+\.(?:com|net|org|in|io|me|ly|gg|xyz|co|info|link|site|shop)\b(?:/\S*)?|\bt\.me/\S+|\bwa\.me/\S+)', re.I)
MENTION_RE = re.compile(r'@[\w.]+')
EMAIL_RE = re.compile(r'\b[\w.+-]+@[\w-]+\.[\w.]+\b')
PHONE_RE = re.compile(r'\+?\d[\d\s-]{7,}\d')


def clean_excerpt(text, n=80):
    """Safe to store publicly: no @mentions, links, emails or phone numbers, max n chars."""
    t = EMAIL_RE.sub('', text or '')
    t = URL_RE.sub('', t)
    t = MENTION_RE.sub('', t)
    t = PHONE_RE.sub('', t)
    t = re.sub(r'\s+', ' ', t).strip()
    return t[:n]


def _plain(text):
    t = unicodedata.normalize('NFKD', (text or '').lower())
    return ''.join(c for c in t if not unicodedata.combining(c))


def _is_emoji(ch):
    o = ord(ch)
    return (0x1F000 <= o <= 0x1FAFF or 0x2600 <= o <= 0x27BF or 0x2300 <= o <= 0x23FF or o in (0x200D, 0xFE0F, 0x2B50, 0x2B55)
            or 0x1F3FB <= o <= 0x1F3FF or unicodedata.category(ch) == 'So')


def emoji_only(text):
    t = MENTION_RE.sub('', text or '')
    rest = [c for c in t if not (c.isspace() or unicodedata.category(c).startswith('P'))]
    return bool(rest) and all(_is_emoji(c) for c in rest)


def _words(plain):
    return re.findall(r"[a-z0-9']+", plain)


# =================================================================== language

ES_W = set('que el los las del muy pero por para con una esto eso fichaje verdad gracias jugador equipo cuando cuanto como '
           'porque mejor tambien va mas nada todo hay esta ser vamos jaja jajaja jajajaja mentira falso bueno buen quien donde '
           'tiene ahora nuevo es un y lo al su sus ni hoy ayer ojala dinero fichar vender real madrid barca'.split())
HI_W = set('hai hain nahi nahin nhi kya kyu kyun kab kaise kaun kitna kitne bhai bhaiya yaar yar bhi aur toh tha thi gaya '
           'gayi raha rahe rahi karo kar ke ka ki mein mai hum tum aap apna accha acha achha bahut bohot bekar bakwas sahi '
           'galat jhooth jhoot jhuth matlab abhi kuch sab wala wali pakka mast zabardast badhiya badiya shukriya dhanyavad '
           'bilkul haan jaldi hoga hogi ho kaha kahan dekho dekh bolo bol'.split())
EN_W = set('the is this and he she will to of it what when not you for are was be they that his with have has deal transfer '
           'great good player club why how who would should could just like love going move news fake true real'.split())
OTHER_W = set('não você muito isso é c\'est pas très je est le les und nicht ist das der die sehr il che non è della'.split())


def detect_lang(text):
    t = text or ''
    if re.search(r'[\u0900-\u097F]', t):
        return 'hi'
    if re.search(r'[\u0600-\u06FF\u0400-\u04FF\u0980-\u0DFF\u0E00-\u0E7F\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]', t):
        return 'other'
    raw = t.lower()
    w = _words(_plain(t))
    es = sum(x in ES_W for x in w) + (2 if re.search(r'[¿¡ñ]', raw) else 0) + (1 if re.search(r'[áéíóú]', raw) else 0)
    hi = sum(x in HI_W for x in w)
    en = sum(x in EN_W for x in w)
    ot = sum(x in OTHER_W for x in raw.split())
    if hi >= 2 and hi > en and hi >= es:
        return 'hi'
    if es >= 2 and es > en and es > hi:
        return 'es'
    if hi == 1 and en == 0 and es == 0:
        return 'hi'
    if es == 1 and en == 0 and hi == 0 and len(w) <= 3:
        return 'es'
    if ot >= 2 and ot > en:
        return 'other'
    return 'en'


# =================================================================== classification

def _rx(*parts):
    return re.compile('|'.join(parts), re.I)


HATE_RE = _rx(
    # threats
    r"\b(i'?ll|i will|gonna|going to|we will)\s+(kill|hurt|beat|find|stab|shoot)\s+(you|u|him|her|them|admin)",
    r'\bkill\s*(your)?self\b', r'\bkys\b', r'\b(hope|wish) (you|u) (die|get hurt)', r'\byou should die\b',
    r'\bmaar\s*(dunga|denge|dalunga|daalunga|dalenge)\b', r'\bjaan se\b', r'\bte voy a matar\b', r'\bte mato\b',
    r'\bojala te mueras\b', r'\bmuerete\b',
    # slurs / abuse (English, Hindi/Hinglish, Spanish)
    r'\bn[i1!]gg(a|er|az|uh)s?\b', r'\bf[a@]gg?[o0]ts?\b', r'\bretard(ed|s)?\b', r'\bch[i1]nks?\b', r'\bpak[i1]s?\b',
    r'\bc[u*]nts?\b', r'\bwhores?\b', r'\bsluts?\b', r'\bmother\s*f\w*', r'\bf+u+c+k+\s*(you|u|off|this page|admin)\b',
    r'\bstfu\b', r'\bbitch(es)?\b', r'\bbastards?\b', r'\bassholes?\b',
    r'\bch[u]?t[i1]y[a]?\b', r'\bmadar\s*chod\b', r'\bbh?en\s*chod\b', r'\bbehen\s*chod\b', r'\bbsdk\b', r'\bgandu\b',
    r'\brandi\b', r'\bharami\b', r'\bkutt?[ea]\b', r'\bkamina\b', r'\bbhadwa\b', r'\blund\b',
    r'\bpendejos?\b', r'\bputa\b', r'\bhijo de puta\b', r'\bmaricon\b', r'\bgilipollas\b', r'\bmalparido\b', r'\bcabron\b',
    # harassment aimed at a person / the page
    r"\b(you|u|ur|you're|youre|admin|page)\s*(is|are|r)?\s*(an?\s+)?(idiot|stupid|moron|dumb|clown|loser|trash|garbage)s?\b",
    r'\b(stupid|idiot|dumb|clown)\s+(admin|page|guy)\b', r'\bshut up\b', r'\bchup\s*(kar|kr)\b', r'\bbewakoof\b', r'\bullu\b',
    r'\b(pagal|gadha)\s+(admin|hai tu|ho tum)\b', r'\b(eres|sos)\s+(un\s+)?(idiota|tonto|estupido|imbecil)\b', r'\bidiota\b', r'\bimbecil\b',
)
SPAM_RE = _rx(
    r'\bfollow (me|back|my)\b', r'\bcheck (out )?my (page|profile|bio|channel|account|acc)\b', r'\bdm (me )?(for|to)\b',
    r'\bpromo(tion)?s?\b', r'\bcollab\b', r'\bgiveaway\b', r'\bfree followers\b', r'\bbuy (cheap )?(followers|likes)\b',
    r'\bearn (money|\$|cash|daily)\b', r'\bcrypto\b', r'\bbitcoin\b', r'\bforex\b', r'\binvest(ment)? (plan|opportunity)\b',
    r'\bonlyfans\b', r'\bwhats ?app\b', r'\btelegram\b', r'\bsub4sub\b', r'\bf4f\b', r'\bl4l\b', r'\bvisit my\b',
    r'\blink in (my )?bio\b', r'\bclick (the|my) link\b', r'\bnudes?\b', r'\bxxx\b', r'\bsexy (girls|pics)\b', r'\bbetting\b',
    r'\bcasino\b', r'\b1xbet\b', r'\bdafabet\b', r'\bstake\.com\b', r'\bgana dinero\b', r'\bsigueme\b', r'\bpaisa kamao\b',
)
DISAGREE_RE = _rx(
    r'\bfake\b', r'\bfalse\b', r'\bnot true\b', r'\bnot real\b', r'\blies?\b', r'\blying\b', r'\bliar\b', r'\bclick ?bait\b',
    r"\b(that'?s|this is|its|it'?s|you'?re|ur)\s+wrong\b", r'\bwrong (news|info)\b', r'\bmisinformation\b', r'\bmade up\b',
    r'\bnonsense\b', r'\brubbish\b', r'\bcap\b', '\U0001f9e2', r'\bnever happened\b', r'\bno source\b',
    r'\bgalat\b', r'\bjh?oo?th\b', r'\bjhuth\b', r'\bbakwas\b', r'\bfaltu\b', r'\bafwa+h?\b', r'\bfake hai\b',
    r'\bfalso\b', r'\bmentira\b', r'\bbulo\b', r'\bno es (verdad|cierto)\b', r'\binvento\b', r'\bhumo\b',
)
NEWER_RE = _rx(
    r'\bnew(er)? report\b', r'\blatest (report|news|update)\b', r'\bjust (announced|confirmed|reported|signed)\b',
    r'\balready (confirmed|signed|announced|done|official|joined)\b', r'\b(now|already) official\b', r"\bofficial now\b",
    r'\bupdate\s*:', r'\baccording to\b', r'\b(said|reported|announced|confirmed) (today|yesterday|this morning)\b',
    r'\bhere we go\b', r'\b(bbc|sky ?sports|romano|fabrizio|espn|the athletic|ornstein|plettenberg|di marzio|marca|guardian|kicker|lequipe)\b',
    r'\bnayi report\b', r'\bnaya update\b', r'\babhi confirm\b', r'\bho gaya\b', r'\bho gayi\b',
    r'\bya es oficial\b', r'\bya (firmo|fichado)\b', r'\bnuevo (reporte|informe)\b', r'\bacaban? de\b',
)
VIDEO_RE = _rx(r'\b(full|whole|complete|poora|pura|puri|completo|entero)\s+(video|vid|vdo)\b', r'\bvideo (link|kaha|kahan|kidhar|donde)\b',
               r'\byoutube\b', r'\byt link\b', r'\blink (for|of|to) (the )?(full )?video\b', r'\bel video\b')
UNKNOWN_RE = _rx(r'\bfee\b', r'\bprice\b', r'\bcost\b', r'\bhow much\b', r'\bsalary\b', r'\bwages?\b', r'\bcontract\b',
                 r'\bhow (many|long) years\b', r'\bwhen\b', r'\bwhat date\b', r'\bmedical\b', r'\bannounce', r'\bshirt number\b',
                 r'\bjersey\b', r'\bnumber\b', r'\bkitn[ae]\b', r'\bpaisa\b', r'\bpaise\b', r'\bkab\b', r'\btarikh\b', r'\bcrore\b',
                 r'\bcuanto\b', r'\bcuando\b', r'\bprecio\b', r'\bsalario\b', r'\bcontrato\b', r'\bfecha\b', r'\bdorsal\b')
Q_START_RE = re.compile(r"^\s*(what|when|why|how|who|where|which|is|are|will|does|did|can|could|should|has|have|any|source|"
                        r"kya|kab|kaise|kyun|kyu|kaun|kitna|kitne|kidhar|kahan|"
                        r"que|cuando|como|por que|quien|donde|cuanto|es verdad|sera)\b", re.I)
Q_ANY_RE = _rx(r'\bkab\b', r'\bkaise\b', r'\bkyun?\b', r'\bkitn[ae]\b', r'\bkaun\b', r'\bany update', r'\bsource\s*(pls|please|\?)',
               r'\bis it (true|real|done|confirmed|official)\b', r'\bes verdad\b', r'\bsach (mein|me)\b')
PRAISE_PAGE_RE = _rx(
    r'\b(love|luv)\s+(this|it|the|your|ur|u)\b', r'\b(great|good|nice|amazing|awesome|top|quality|brilliant|best|solid|reliable)\s+'
    r'(work|job|page|post|content|account|admin|updates?|news|stuff|info)\b', r'\bkeep (it up|going|posting)\b', r'\bwell done\b',
    r'\b(thanks|thank you|thx|ty)\b', r'\bbest (page|account|source)\b', r'\bw page\b', r'\bgoat(ed)? page\b', r'\bunderrated page\b',
    r'\baccha kaam\b', r'\bacha kaam\b', r'\bbahut (accha|acha|badhiya|badiya)\b', r'\bbohot (accha|acha|badhiya|badiya)\b',
    r'\bshukriya\b', r'\bdhanyavad\b', r'\bbadhiya (page|kaam|post)\b', r'\bbuen trabajo\b', r'\bme encanta\b', r'\bgracias\b',
    r'\bla mejor pagina\b', r'\bsigue asi\b', r'\bexcelente (pagina|trabajo|contenido)\b',
)
PRAISE_SHORT_RE = _rx(r'\b(nice|great|amazing|awesome|love it|loved it|brilliant|superb|fantastic|quality|legend|goat|w|mast|zabardast|'
                      r'shandar|kamaal|badhiya|badiya|excelente|genial|buenisimo|brutal|top)\b')
LAUGH_RE = _rx(r'\b(lol|lmao|lmfao|rofl|haha+|hehe+|jaja+|jeje+|hahaha+)\b')


def _classify_rules(text, label=None, blocked=()):
    """Rule-based. Returns (type, flag_reason_or_None, subkind) where subkind is one of the
    template kinds for replies (question/unknown/video/debate/praise/disagreement/recheck/joke) or None."""
    raw = text or ''
    plain = _plain(raw)
    for w in blocked or ():
        if w and _plain(w) in plain:
            return 'hate', 'blocked word', None
    if HATE_RE.search(plain):
        return 'hate', 'abusive or threatening', None
    has_link = bool(URL_RE.search(raw))
    no_mentions = MENTION_RE.sub('', raw).strip()
    if SPAM_RE.search(plain):
        return 'spam', None, None
    disagree = bool(DISAGREE_RE.search(plain)) or '\U0001f9e2' in raw
    if label == 'FAKE' and disagree and not has_link and not NEWER_RE.search(plain):
        disagree = False  # "fake" under a post that already says FAKE is agreement
    if has_link:
        if disagree:
            return 'disagreement', 'recheck requested', 'recheck'
        return 'spam', None, None
    if MENTION_RE.search(raw) and not re.sub(r'[\s\W_]', '', no_mentions, flags=re.U):
        return 'tag', None, None  # only tags a friend / punctuation
    if disagree:
        if NEWER_RE.search(plain):
            return 'disagreement', 'recheck requested', 'recheck'
        return 'disagreement', None, 'disagreement'
    if VIDEO_RE.search(plain):
        return 'question', None, 'video'
    exclaim = re.match(r'\s*(what an?|how (good|great|bad|lucky))\b', plain)  # "what a player" is not a question
    q = '?' in raw or '¿' in raw or (Q_START_RE.search(plain) and not exclaim) or Q_ANY_RE.search(plain)
    if q:
        return 'question', None, ('unknown' if UNKNOWN_RE.search(plain) else 'question')
    if emoji_only(raw):
        return 'joke', None, 'joke'
    words = _words(plain)
    if PRAISE_PAGE_RE.search(plain) or (len(words) <= 3 and PRAISE_SHORT_RE.search(plain)):
        return 'praise', None, 'praise'
    if LAUGH_RE.search(plain) and len(words) <= 6:
        return 'joke', None, 'joke'
    return 'debate', None, 'debate'


def classify(text, label=None, blocked=()):
    """Rules first; then any question/debate/disagreement that states or questions a FACT
    (minutes, goals, fees, 'already signed', 'this is wrong') becomes kind 'claim': it is
    answered only with checked data, never with a generic line."""
    import factcheck
    ctype, flag, kind = _classify_rules(text, label, blocked)
    if ctype in ('question', 'debate', 'disagreement') and kind not in ('video', 'recheck') \
            and factcheck.is_factual_claim(text):
        kind = 'claim'
    return ctype, flag, kind


# =================================================================== facts + replies

def _outlet(o):
    return 'Fabrizio Romano' if (o or '').startswith('Fabrizio Romano') else (o or '')


def post_facts(post, lang='en'):
    """Everything a reply may say about the post. Nothing else is ever claimed."""
    label = post.get('status_label') or 'RUMOUR'
    player = post.get('player') or 'this player'
    srcs = [s for s in (post.get('sources') or []) if s.get('outlet')]
    src = max(srcs, key=lambda s: s.get('published') or '') if srcs else None
    when = (src or {}).get('published') or post.get('published_at')
    try:
        d = datetime.fromisoformat(when).astimezone(common.IST)
        date = f'{d.day} {T.ES_MONTHS[d.month - 1]}' if lang == 'es' else f'{d.day} {d:%b}'
    except Exception:
        date = {'es': 'la fecha del post', 'hi': 'post wale din'}.get(lang, 'the day we posted')
    key = (post.get('key') or '').split('|')
    dest = key[2] if len(key) > 2 and key[2] not in ('', '-') else None
    L = lang if lang in T.STATUS else 'en'
    status = T.STATUS[L].get(label, T.STATUS[L]['RUMOUR']).format(player=player)
    return {'player': player, 'label': label, 'club': dest, 'source': _outlet(src['outlet']) if src else
            {'es': 'los medios del post', 'hi': 'post wale outlets'}.get(lang, 'the outlets in the caption'),
            'date': date, 'status': status, 'Status': status[:1].upper() + status[1:], 'video': T.VIDEO_URL,
            'sources': [f"{_outlet(s['outlet'])} ({(s.get('published') or '')[:10]}): {s.get('title', '')[:140]}" for s in srcs[:6]]}


def caption_facts(post, lang='en'):
    """Facts for a post the bot didn't make: ONLY what its own caption says."""
    cap = post.get('caption') or ''
    m = re.search(r'^\s*Source[s]?:\s*(.+)$', cap, re.I | re.M)
    source, date = None, None
    if m:
        line = m.group(1).strip()
        dm = re.search(r'(\d{1,2}\s+[A-Z][a-z]{2}(?:\s+\d{4})?)', line)
        date = dm.group(1) if dm else None
        source = re.sub(r'\(.*?\)', '', line).strip(' .,;-') or None
    if source and not date:
        try:
            d = datetime.fromisoformat(post.get('published_at')).astimezone(common.IST)
            date = f'{d.day} {T.ES_MONTHS[d.month - 1]}' if lang == 'es' else f'{d.day} {d:%b}'
        except Exception:
            date = {'es': 'la fecha del post', 'hi': 'post wale din'}.get(lang, 'the day we posted')
    return {'player': None, 'label': None, 'club': None, 'source': source, 'date': date, 'status': None,
            'Status': None, 'video': T.VIDEO_URL, 'sources': [], 'caption': cap[:600],
            'story': bool(STORY_RE.search(cap)), 'caption_only': True}


def sanitize(reply):
    """1-2 short sentences, no hashtags, no @mentions, no links except the full-video link."""
    r = (reply or '').replace('\u2014', ',').replace('\u2013', '-')
    keep = T.VIDEO_URL in r
    r = r.replace(T.VIDEO_URL, '\x00')
    r = URL_RE.sub('', r)
    r = re.sub(r'#\w+', '', r)
    r = MENTION_RE.sub('', r)
    r = r.replace('\x00', T.VIDEO_URL if keep else '')
    r = re.sub(r'\s+', ' ', r).strip()
    return r[:MAX_REPLY_LEN].strip()


MONEY_RE = re.compile(r'[€£$₹]|\b\d+\s*(m|mn|million|bn|billion|crore|lakh|millones|k)\b|\bfee of\b', re.I)


def reply_ok(reply, facts):
    """Checks a reply (from Claude) before it is posted."""
    if not reply or len(reply) > MAX_REPLY_LEN or '#' in reply or '@' in reply:
        return False
    if URL_RE.search(reply.replace(T.VIDEO_URL, '')):
        return False
    if HATE_RE.search(_plain(reply)) or MONEY_RE.search(reply):
        return False
    if len([s for s in re.split(r'(?<=[.!?])\s+', reply.strip()) if s]) > 2:
        return False
    return True


def pick_template(lang, tone, kind, facts, recent, rng, at):
    """A template that was not used in the last 24 h. Returns (template_id, text) or (None, None)."""
    L = lang if lang in T.TEMPLATES else 'en'
    tone = tone if tone in T.TONES else 'friendly'
    opts = T.TEMPLATES[L][tone][kind]
    # never use a template that needs a fact we don't have (caption-only posts)
    usable = [i for i, o in enumerate(opts)
              if all(facts.get(k) for k in re.findall(r'\{(\w+)\}', o))]
    if not usable:
        return None, None
    cutoff = at - TEMPLATE_REUSE
    used = {r['id'] for r in recent if _dt(r.get('at')) and _dt(r['at']) > cutoff}
    free = [i for i in usable if f'{L}/{tone}/{kind}/{i}' not in used]
    if not free:
        if kind in ('praise', 'joke', 'debate'):
            return None, None  # never copy-paste thanks; just skip
        last = {r['id']: r['at'] for r in recent}
        free = [min(usable, key=lambda i: last.get(f'{L}/{tone}/{kind}/{i}', ''))]
    i = rng.choice(free)
    return f'{L}/{tone}/{kind}/{i}', sanitize(opts[i].format(**facts))


# =================================================================== Claude (optional)

CLAUDE_SYSTEM = (
    "You write replies to Instagram comments for The Football Arc (@futballarc), a football transfer news page. "
    "Rules you must follow: reply in the comment's language (English, Hindi/Hinglish or Spanish; otherwise English). "
    "One or two short sentences, sounding like a funny human fan admin: light football banter, one emoji is welcome, "
    "joke about the situation or the club, never about the commenter (no insults, no looks, nationality or religion). "
    "Never corporate. No hashtags, no links, "
    "no @mentions, no em dashes. Never insult, mock or argue; no slurs; nothing about politics or religion; no medical "
    "or legal claims; no personal data; no promises (giveaways, follow-backs, results). Never claim anything about "
    "players, clubs, fees, dates or contracts beyond the facts given; if the comment asks something the facts do not "
    "cover, say we'll update when there's news. If someone says the post is fake or wrong, stay calm and name the "
    "source and its date from the facts. If the comment is spam, hateful, threatening or harassing, set type to spam "
    "or hate and leave reply empty. If no reply is needed, set skip to true. When post_facts has caption_only true, "
    "the caption is the ONLY source of facts: say nothing the caption doesn't say. When post_facts.story is true the "
    "post is a story (Big Match, Forgotten Battles, or Jasey 'The Cliq Arc', which is an original fictional series): "
    "talk about the story or the match as a story and never present fiction as real events. Answer only with the JSON schema.")
CLAUDE_SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['type', 'language', 'reply', 'skip'],
                 'properties': {'type': {'type': 'string', 'enum': ['question', 'debate', 'praise', 'disagreement', 'joke', 'spam', 'hate']},
                                'language': {'type': 'string', 'enum': ['en', 'hi', 'es', 'other']},
                                'reply': {'type': 'string'}, 'skip': {'type': 'boolean'}}}


def claude_reply(text, ctype, lang, facts, tone, cfg):
    """Returns {type, language, reply, skip} or None. Only the cleaned comment text is sent (no usernames)."""
    key = common.secret('ANTHROPIC_API_KEY')
    if not key:
        return None
    try:
        import anthropic
    except ImportError:
        return None
    wants_video = bool(VIDEO_RE.search(_plain(text)))
    info = {'comment': clean_excerpt(text, 300), 'rule_based_type': ctype, 'rule_based_language': lang, 'tone': tone,
            'post_facts': {k: facts.get(k) for k in ('player', 'label', 'club', 'source', 'date', 'sources',
                                                     'caption', 'story', 'caption_only') if facts.get(k) is not None},
            'full_video_link_allowed': T.VIDEO_URL if wants_video else None}
    try:
        client = anthropic.Anthropic(api_key=key)
        resp = client.beta.messages.create(
            model=(cfg.get('caption') or {}).get('model', 'claude-opus-5-6'), max_tokens=1500,
            betas=['server-side-fallback-2026-07-01'], fallbacks='default', system=CLAUDE_SYSTEM,
            output_config={'effort': 'low', 'format': {'type': 'json_schema', 'schema': CLAUDE_SCHEMA}},
            messages=[{'role': 'user', 'content': json.dumps(info, ensure_ascii=False)}])
        if resp.stop_reason in ('refusal', 'schema_enforcement_failed', 'max_tokens'):
            return None
        out = json.loads(next(b.text for b in resp.content if b.type == 'text'))
        if not wants_video:
            out['reply'] = (out.get('reply') or '').replace(T.VIDEO_URL, '')
        return out
    except Exception as e:
        log.warning('comments: Claude call failed (%s), using templates', type(e).__name__)
        return None


# =================================================================== state

def _dt(s):
    if not s:
        return None
    try:
        s = re.sub(r'([+-]\d{2})(\d{2})$', r'\1:\2', str(s)).replace('Z', '+00:00')
        d = datetime.fromisoformat(s)
        return d if d.tzinfo else d.replace(tzinfo=common.UTC)
    except ValueError:
        return None


def load_state(path):
    """On disk: {"version": 1, "comments": [record, ...], "recent_templates": [...]} (a list, so the
    admin panel can read it). In memory "comments" is {comment_id: record}."""
    s = common.read_json(path, {})
    if isinstance(s, list):
        s = {'comments': s}
    if not isinstance(s, dict):
        s = {}
    recs = s.get('comments') or []
    if isinstance(recs, dict):
        recs = list(recs.values())
    s['comments'] = {r['comment_id']: r for r in recs if isinstance(r, dict) and r.get('comment_id')}
    s.setdefault('version', 1); s.setdefault('recent_templates', [])
    return s


def save_state(path, s):
    out = {'version': s.get('version', 1),
           'comments': sorted(s['comments'].values(), key=lambda r: str(r.get('timestamp') or '')),
           'recent_templates': s.get('recent_templates', [])}
    if s.get('catchup_done'):
        out['catchup_done'] = s['catchup_done']
    common.write_json(path, out)


def prune_state(s, at):
    s['comments'] = {k: v for k, v in s['comments'].items()
                     if (_dt(v.get('replied_at')) or _dt(v.get('timestamp')) or at) > at - KEEP_STATE}
    s['recent_templates'] = [r for r in s['recent_templates'] if _dt(r.get('at')) and _dt(r['at']) > at - TEMPLATE_REUSE]


def settings(ctrl):
    c = dict(DEFAULTS)
    c.update((ctrl or {}).get('comments') or {})
    if c.get('tone') not in T.TONES:
        c['tone'] = 'friendly'
    for k in ('daily_cap', 'hourly_cap', 'per_run_cap'):
        try:
            c[k] = max(0, int(c[k]))
        except (TypeError, ValueError):
            c[k] = DEFAULTS[k]
    c['blocked_words'] = [str(w) for w in (c.get('blocked_words') or []) if str(w).strip()]
    return c


def _record(state, c, media_id, lang, ctype, excerpt, reply=None, replied_at=None, hidden=False, flagged=False, flag_reason=None):
    state['comments'][c['id']] = {'comment_id': c['id'], 'media_id': media_id, 'timestamp': c.get('timestamp'),
                                  'lang': lang, 'type': ctype, 'text_excerpt': excerpt, 'reply': reply,
                                  'replied_at': replied_at, 'hidden': hidden, 'flagged': flagged, 'flag_reason': flag_reason}


def _log(action, c, media_id, lang, ctype, **kw):
    try:
        common.log_event('comment', action=action, comment_id=c['id'], media_id=media_id, lang=lang, type=ctype, **kw)
    except Exception:
        pass


# =================================================================== main

def run(cfg, ctrl=None, client=None, sleep=None, rng=None, clock=None, claude=None,
        state_path=None, posts_path=None, factcheck=None):
    """One pass over recent comments. Never raises."""
    summary = {'checked': 0, 'replied': 0, 'hidden': 0, 'flagged': 0, 'skipped': 0}
    try:
        _run(cfg, ctrl if ctrl is not None else common.load_control(), client, sleep or time.sleep, rng or random.Random(),
             clock or common.now, claude, state_path or COMMENTS_F, posts_path or POSTS_F, summary, factcheck)
    except Exception as e:
        log.warning('comments: step failed (%s), skipped this run', type(e).__name__)
        summary['error'] = type(e).__name__
        try:
            common.log_event('comment', action='error', error=type(e).__name__)
        except Exception:
            pass
    return summary


def _run(cfg, ctrl, client, sleep, rng, clock, claude, state_path, posts_path, summary, factcheck=None):
    if factcheck is None:
        import factcheck as _fc
        factcheck = _fc.check_claim
    st = settings(ctrl)
    if not st['enabled']:
        summary['off'] = 'disabled in control.json'; return
    ks = common.kill_switch()
    if ks:
        summary['off'] = ks; return
    started = time.monotonic()
    at = clock()
    state = load_state(state_path)
    prune_state(state, at)
    bot_posts = {p['media_id']: p for p in common.read_json(posts_path, []) if p.get('media_id')}
    client = client or Graph(cfg)
    try:
        me = (client.username() or '').lower()
    except Exception as e:
        log.warning('comments: could not read our username (%s), skipping', type(e).__name__)
        summary['error'] = 'username'; return
    if not me:
        summary['error'] = 'username'; return
    try:
        media = client.media()
    except Exception as e:
        log.warning('comments: could not list our posts (%s)', type(e).__name__)
        summary['error'] = 'media list'; return
    posts = []
    for m in media:
        ts = _dt(m.get('timestamp'))
        if not m.get('id') or not ts or at - ts > MEDIA_MAX_AGE or not m.get('comments_count'):
            continue
        bp = bot_posts.get(m['id'])
        posts.append(bp if bp else {'media_id': m['id'], 'caption': m.get('caption') or '', 'published_at': ts.isoformat(),
                                    'media_type': m.get('media_type'), 'caption_only': True})
    summary['media_listed'], summary['media_with_comments'] = len(media), len(posts)
    catchup = not state.get('catchup_done')
    max_age = CATCHUP_MAX_AGE if catchup else COMMENT_MAX_AGE
    if not posts:
        if catchup:
            state['catchup_done'] = at.isoformat()
        save_state(state_path, state); return
    if claude is None:
        use_claude = st.get('use_claude', True) and bool(common.secret('ANTHROPIC_API_KEY'))
        claude = claude_reply if use_claude else (lambda *a, **k: None)

    # ---- gather new comments
    cands = []
    for p in posts:
        mid = p['media_id']
        try:
            items = client.comments(mid)
        except Exception as e:
            log.warning('comments: could not read comments for a post (%s)', type(e).__name__)
            continue
        for c in items or []:
            cid, ts = c.get('id'), _dt(c.get('timestamp'))
            if not cid or cid in state['comments'] or not ts or at - ts > max_age:
                continue
            if (c.get('username') or '').lower() == me:
                continue  # our own comment
            summary['checked'] += 1
            reps = (c.get('replies') or {}).get('data') or []
            if any((r.get('username') or '').lower() == me for r in reps):
                summary['skipped'] += 1; continue  # we (or the owner) already answered
            text = c.get('text') or ''
            ctype, flag, kind = classify(text, p.get('status_label'), st['blocked_words'])
            cands.append({'c': c, 'post': p, 'mid': mid, 'text': text, 'type': ctype, 'flag': flag, 'kind': kind,
                          'lang': detect_lang(text), 'likes': c.get('like_count') or 0})

    # ---- moderation first: spam and hate are hidden, never answered
    hides = 0
    for x in [x for x in cands if x['type'] in ('spam', 'hate')]:
        _moderate(client, state, x, summary, hides < HIDE_RUN_CAP)
        hides += 1
        save_state(state_path, state)

    # ---- replies, most useful first
    pool = [x for x in cands if x['type'] not in ('spam', 'hate')]
    for x in [x for x in pool if x['type'] == 'tag']:
        _record(state, x['c'], x['mid'], x['lang'], 'tag', clean_excerpt(x['text']))
        _log('skipped', x['c'], x['mid'], x['lang'], 'tag', reason='only tags a friend'); summary['skipped'] += 1
    pool = [x for x in pool if x['type'] != 'tag']
    pool.sort(key=lambda x: (PRIORITY.get(x['type'], 9), -x['likes'], x['c'].get('timestamp') or ''))

    def replies_since(delta, mid=None):
        return sum(1 for v in state['comments'].values() if v.get('reply') and _dt(v.get('replied_at'))
                   and at - _dt(v['replied_at']) <= delta and (mid is None or v.get('media_id') == mid))

    per_post, done, slept, stopped = {}, 0, 0.0, None
    for x in pool:
        c, mid = x['c'], x['mid']
        if stopped is None:
            if done >= st['per_run_cap']:
                stopped = 'per_run_cap'
            elif replies_since(timedelta(hours=1)) >= st['hourly_cap']:
                stopped = 'hourly_cap'
            elif replies_since(timedelta(hours=24)) >= st['daily_cap']:
                stopped = 'daily_cap'
            elif time.monotonic() - started > RUN_BUDGET:
                stopped = 'time budget'
        if stopped:
            if x['flag']:
                _flag_only(state, x, summary)
            summary['skipped'] += 1; continue  # left for a later run (not stored) unless flagged
        if per_post.get(mid, 0) >= PER_POST_RUN_CAP or replies_since(timedelta(hours=24), mid) >= PER_POST_DAY_CAP:
            if x['flag']:
                _flag_only(state, x, summary)
            summary['skipped'] += 1; continue
        chance = REPLY_CHANCE.get(x['type'])
        if chance is not None and rng.random() > chance:
            _record(state, c, mid, x['lang'], x['type'], clean_excerpt(x['text']))
            _log('skipped', c, mid, x['lang'], x['type'], reason='not every comment needs a reply')
            summary['skipped'] += 1; save_state(state_path, state); continue

        reply, tpl_id, ctype, kind, lang = None, None, x['type'], x['kind'], x['lang']
        rlang = lang if lang in T.LANGS else 'en'
        facts = caption_facts(x['post'], rlang) if x['post'].get('caption_only') else post_facts(x['post'], rlang)
        if facts.get('caption_only'):
            if facts['story'] and kind in ('question', 'disagreement', 'recheck', 'unknown', 'claim'):
                kind = 'story_skip'   # a story post: templates can't talk about the story itself
            elif kind == 'question':
                kind = 'unknown'      # caption has no answer: "we'll share more when there's news"
        if kind == 'claim':
            fc = None
            try:
                fc = factcheck(x['text'], facts, rlang, st['tone'], cfg)
            except Exception:
                fc = None
            if not fc:   # no data (or no Claude key): never post a generic line to a factual claim
                _record(state, c, mid, lang, ctype, clean_excerpt(x['text']), flagged=True, flag_reason='needs a fact check')
                _log('flagged', c, mid, lang, ctype, reason='factual claim, no checked data to answer with')
                summary['flagged'] += 1; summary['skipped'] += 1; save_state(state_path, state); continue
            x['factcheck'] = {'verdict': fc['verdict'], 'claim': fc.get('claim', '')[:120],
                              'evidence': [f"{e['fact'][:100]} ({e['source'][:60]})" for e in fc['evidence_used'][:4]]}
        cl = None
        try:
            cl = None if kind == 'claim' else claude(x['text'], ctype, lang, facts, st['tone'], cfg)
        except Exception:
            cl = None
        if cl and cl.get('type') in ('spam', 'hate'):
            x.update(type=cl['type'], flag='abusive or threatening' if cl['type'] == 'hate' else None)
            _moderate(client, state, x, summary, hides < HIDE_RUN_CAP); hides += 1
            save_state(state_path, state); continue
        if cl and cl.get('skip'):
            _record(state, c, mid, lang, cl.get('type') or ctype, clean_excerpt(x['text']))
            _log('skipped', c, mid, lang, cl.get('type') or ctype, reason='Claude: no reply needed')
            summary['skipped'] += 1; save_state(state_path, state); continue
        if cl and cl.get('type') in PRIORITY and cl.get('type') != ctype and kind not in ('video', 'recheck', 'unknown'):
            ctype = cl['type']; kind = ctype
        recent_texts = {v.get('reply') for v in state['comments'].values()
                        if v.get('reply') and _dt(v.get('replied_at')) and at - _dt(v['replied_at']) <= TEMPLATE_REUSE}
        if kind == 'claim':
            reply = sanitize(fc['reply'])
        if not reply and cl and cl.get('reply'):
            cand = sanitize(cl['reply'])
            if reply_ok(cand, facts) and cand not in recent_texts:
                reply = cand
        if not reply and kind != 'story_skip':
            tpl_id, reply = pick_template(rlang, st['tone'], kind, facts, state['recent_templates'], rng, at)
            if reply and reply in recent_texts and kind in ('praise', 'joke', 'debate'):
                tpl_id, reply = None, None
        if not reply:
            _record(state, c, mid, lang, ctype, clean_excerpt(x['text']), flagged=bool(x['flag']), flag_reason=x['flag'])
            _log('skipped', c, mid, lang, ctype, reason='no fresh template', flagged=bool(x['flag']))
            summary['skipped'] += 1; summary['flagged'] += bool(x['flag'])
            save_state(state_path, state); continue

        if done > 0:  # polite random gap between replies
            gap = rng.uniform(*SLEEP_RANGE)
            if slept + gap > SLEEP_BUDGET:
                stopped = 'sleep budget'
                if x['flag']:
                    _flag_only(state, x, summary)
                summary['skipped'] += 1; continue
            sleep(gap); slept += gap
        try:
            client.reply(c['id'], reply)
        except GraphError as e:  # deleted comment, no permission...: don't try again
            _record(state, c, mid, lang, ctype, clean_excerpt(x['text']), flagged=bool(x['flag']), flag_reason=x['flag'])
            _log('reply_failed', c, mid, lang, ctype, error=str(e)[:120]); summary['skipped'] += 1
            summary['flagged'] += bool(x['flag']); save_state(state_path, state); continue
        except Exception as e:  # network: leave it for the next run
            _log('reply_failed', c, mid, lang, ctype, error=type(e).__name__); summary['skipped'] += 1; continue
        now_s = clock().isoformat()
        _record(state, c, mid, lang, ctype, clean_excerpt(x['text']), reply=reply, replied_at=now_s,
                flagged=bool(x['flag']), flag_reason=x['flag'])
        if tpl_id:
            state['recent_templates'].append({'id': tpl_id, 'at': now_s})
        _log('replied', c, mid, lang, ctype, reply=reply,
             source='factcheck' if x.get('factcheck') else ('template' if tpl_id else 'claude'),
             factcheck=x.get('factcheck'), flagged=bool(x['flag']), flag_reason=x['flag'])
        summary['replied'] += 1; summary['flagged'] += bool(x['flag'])
        done += 1; per_post[mid] = per_post.get(mid, 0) + 1
        save_state(state_path, state)
    if stopped:
        summary['stopped'] = stopped
    elif catchup:
        state['catchup_done'] = at.isoformat()   # catch-up finished; from now on only the last 48 h
    summary['catchup'] = catchup
    save_state(state_path, state)
    log.info('comments: %s', summary)


def _flag_only(state, x, summary):
    """A recheck request we could not answer this run: store it flagged so the owner sees it.
    It is then not answered later (flag is what matters)."""
    c = x['c']
    _record(state, c, x['mid'], x['lang'], x['type'], clean_excerpt(x['text']), flagged=True, flag_reason=x['flag'])
    _log('flagged', c, x['mid'], x['lang'], x['type'], flag_reason=x['flag'])
    summary['flagged'] += 1


def _moderate(client, state, x, summary, may_hide):
    c, hate = x['c'], x['type'] == 'hate'
    hidden = False
    if may_hide:
        try:
            client.hide(c['id']); hidden = True
        except Exception as e:
            _log('hide_failed', c, x['mid'], x['lang'], x['type'], error=type(e).__name__)
    # abuse and spam text is not republished in the public repo
    excerpt = '[hidden: abusive]' if hate else '[hidden: spam]'
    flag = (x['flag'] or 'abusive or threatening') if hate else None
    if not hidden and not hate:
        summary['skipped'] += 1
        return  # try hiding again next run
    _record(state, c, x['mid'], x['lang'], x['type'], excerpt, hidden=hidden, flagged=hate, flag_reason=flag)
    _log('hidden' if hidden else 'flagged', c, x['mid'], x['lang'], x['type'], flagged=hate, flag_reason=flag)
    summary['hidden'] += hidden; summary['flagged'] += hate
