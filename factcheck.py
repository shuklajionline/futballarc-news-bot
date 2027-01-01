"""Data-backed replies to comments that state or question a FACT
("Rio IS getting minutes", "he already signed", "that fee is wrong").

1. is_factual_claim(text): does the comment make a checkable claim?
2. fpl_stats(names): official Premier League fantasy data (fantasy.premierleague.com
   public API, cached for 6 h): minutes, starts, appearances, goals, assists.
3. check_claim(...): Claude (claude-opus-5-6) with the Anthropic web search tool and the
   data above returns a verdict (right / wrong / partly / unknown) plus a short, lightly
   funny reply. Every number in the reply must come from the evidence list, or the
   reply is thrown away.

Without ANTHROPIC_API_KEY, check_claim returns None and the caller flags the comment
for the owner instead of posting a generic line. Nothing is ever invented."""
import json, re, time, unicodedata

import common

log = common.get_logger()
FPL_F = common.STATE / 'fpl_cache.json'
FPL_URL = 'https://fantasy.premierleague.com/api/bootstrap-static/'

CLAIM_RE = re.compile(
    r"\d|\bminutes?\b|\bmins\b|\bgoals?\b|\bassists?\b|\bstarts?\b|\bstarted\b|\bbench(ed)?\b|\bapps\b|appearances|"
    r"\bplay(s|ed|ing)? (every|all|a lot|loads)|getting (minutes|games|chances)|\bcaps?\b|\bfee\b|\bmillion\b|"
    r"\bcontract\b|\bexpires?\b|already (signed|joined|left|gone)|\bsigned\b|\bloan\b|\binjur|"
    r"what (are|r) (you|u) (on about|talking about)|\bnot true\b|\bwrong\b|\bfake\b|\bcap\b|\bliar\b|"
    r"(is|isn'?t|was|wasn'?t|has|hasn'?t|does|doesn'?t|did|didn'?t) (even )?(play|start|score|sign)", re.I)


def is_factual_claim(text):
    t = (text or '').strip()
    if len(t) < 6:
        return False
    return bool(CLAIM_RE.search(t))


# ------------------------------------------------------------------ FPL data

def _norm(s):
    return unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()


def _fpl_elements():
    c = common.read_json(FPL_F, {})
    if c.get('_t', 0) > time.time() - 6 * 3600 and c.get('elements'):
        return c['elements'], c.get('teams', {})
    try:
        r = common.http_get(FPL_URL, timeout=30)
        r.raise_for_status()
        d = r.json()
    except Exception as e:
        log.warning('fpl: fetch failed (%s)', type(e).__name__)
        return c.get('elements', []), c.get('teams', {})
    keep = ('id', 'first_name', 'second_name', 'web_name', 'team', 'minutes', 'starts', 'goals_scored',
            'assists', 'status', 'news')
    els = [{k: e.get(k) for k in keep} for e in d.get('elements', [])]
    teams = {str(t['id']): t['name'] for t in d.get('teams', [])}
    common.write_json(FPL_F, {'_t': time.time(), 'elements': els, 'teams': teams})
    return els, teams


def fpl_stats(text_blobs, max_players=3, elements=None, teams=None):
    """Find Premier League players named in the given texts and return their season stats."""
    if elements is None:
        elements, teams = _fpl_elements()
    blob = _norm(' '.join(text_blobs))
    words = set(re.findall(r"[a-z][a-z'\-]{2,}", blob))
    out = []
    for e in elements:
        names = {_norm(e.get('web_name')), _norm(e.get('second_name'))}
        full = _norm(f"{e.get('first_name', '')} {e.get('second_name', '')}")
        if full in blob or any(n and n in words for n in names):
            out.append({'player': f"{e['first_name']} {e['second_name']}", 'club': (teams or {}).get(str(e.get('team')), ''),
                        'pl_minutes': e.get('minutes'), 'pl_starts': e.get('starts'),
                        'pl_goals': e.get('goals_scored'), 'pl_assists': e.get('assists'),
                        'source': 'official FPL data (fantasy.premierleague.com)'})
        if len(out) >= max_players:
            break
    return out


# ------------------------------------------------------------------ Claude verdict

SYSTEM = (
    "You reply to comments on The Football Arc, a football transfer news page on Instagram and YouTube. "
    "The comment makes or questions a factual claim. Work out the claim (who, what, the number), then check it "
    "against the evidence you are given and, if needed, a web search (prefer official club/league pages, the "
    "Premier League site, BBC, Sky, ESPN, The Athletic, Opta/The Analyst, FBref, Transfermarkt). "
    "Verdict: 'right' if the commenter is correct, 'wrong' if not, 'partly' if some of it is right, 'unknown' if "
    "you cannot find solid data. Then write ONE reply (max 2 short sentences, under 220 characters) in the "
    "comment's language: admit it plainly when they're right, correct kindly when they're wrong, say which part "
    "when partly right. Use the actual numbers and name the source briefly. Light football banter and one emoji "
    "are welcome: joke about the situation or the club, never about the commenter, their looks, nationality or "
    "religion; no insults, no slurs, no politics. Never invent or round a number you did not find; every number "
    "in the reply must appear in evidence_used. No links, hashtags or @mentions. If the verdict is 'unknown', "
    "leave reply empty. Answer only with the JSON schema.")

SCHEMA = {'type': 'object', 'additionalProperties': False,
          'required': ['claim', 'verdict', 'reply', 'evidence_used'],
          'properties': {
              'claim': {'type': 'string'},
              'verdict': {'type': 'string', 'enum': ['right', 'wrong', 'partly', 'unknown']},
              'reply': {'type': 'string'},
              'evidence_used': {'type': 'array', 'items': {
                  'type': 'object', 'additionalProperties': False, 'required': ['fact', 'source'],
                  'properties': {'fact': {'type': 'string'}, 'source': {'type': 'string'}}}}}}

NUM_RE = re.compile(r'\d+(?:[.,]\d+)?')


def validate(out):
    """Keep a reply only if it is sane and every number in it is backed by evidence."""
    if not isinstance(out, dict) or out.get('verdict') not in ('right', 'wrong', 'partly'):
        return None
    reply = re.sub(r'https?://\S+|#\w+|@\w+', '', (out.get('reply') or '')).strip()
    if not reply or len(reply) > 240:
        return None
    ev = ' '.join(f"{e.get('fact', '')} {e.get('source', '')}" for e in out.get('evidence_used') or [])
    if not out.get('evidence_used') or any(n not in ev for n in NUM_RE.findall(reply)):
        return None
    if not all((e.get('source') or '').strip() for e in out['evidence_used']):
        return None
    return {**out, 'reply': reply}


def check_claim(comment, post_facts, lang, tone, cfg, stats=None, client=None):
    """Returns a validated {claim, verdict, reply, evidence_used} or None (flag it instead)."""
    key = common.secret('ANTHROPIC_API_KEY')
    if client is None:
        if not key:
            return None
        try:
            import anthropic
        except ImportError:
            return None
        client = anthropic.Anthropic(api_key=key)
    if stats is None:
        stats = fpl_stats([comment, post_facts.get('caption') or '', post_facts.get('player') or ''])
    info = {'comment': comment[:400], 'language_hint': lang, 'tone': tone,
            'post': {k: v for k, v in post_facts.items() if k in ('player', 'label', 'club', 'source', 'date',
                                                                 'sources', 'caption', 'story') and v},
            'stats': stats, 'today': common.now().date().isoformat()}
    msgs = [{'role': 'user', 'content': json.dumps(info, ensure_ascii=False)}]
    try:
        for _ in range(3):  # web search can pause a long turn; continue it
            resp = client.beta.messages.create(
                model=(cfg.get('caption') or {}).get('model', 'claude-opus-5-6'), max_tokens=6000,
                betas=['server-side-fallback-2026-07-01'], fallbacks='default', system=SYSTEM,
                tools=[{'type': 'web_search_20260318', 'name': 'web_search', 'max_uses': 3}],
                output_config={'effort': 'medium', 'format': {'type': 'json_schema', 'schema': SCHEMA}},
                messages=msgs)
            if resp.stop_reason == 'pause_turn':
                msgs = msgs + [{'role': 'assistant', 'content': resp.content}]
                continue
            break
        if resp.stop_reason in ('refusal', 'schema_enforcement_failed', 'max_tokens', 'pause_turn'):
            return None
        texts = [b.text for b in resp.content if getattr(b, 'type', '') == 'text' and b.text.strip()]
        return validate(json.loads(texts[-1])) if texts else None
    except Exception as e:
        log.warning('factcheck: Claude call failed (%s)', type(e).__name__)
        return None
