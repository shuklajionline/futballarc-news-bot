"""Data-backed replies to comments that state or question a FACT
("Rio IS getting minutes", "he already signed", "that fee is wrong").

1. is_factual_claim(text): does the comment make a checkable claim?
2. fpl_stats(names): official Premier League fantasy data (fantasy.premierleague.com
   public API, cached for 6 h): minutes, starts, appearances, goals, assists.
3. numbers_backed(): the guard. Every number in a reply must appear in the fetched data.

The main bot run flags factual claims; ai_reply.py (comments-ai workflow) answers them with
a small free model running on the GitHub runner. No paid API key anywhere."""
import re, time, unicodedata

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


# ------------------------------------------------------------------ number guard

NUM_RE = re.compile(r'\d+(?:[.,]\d+)?')


def numbers(text):
    return {n.replace(',', '.') for n in NUM_RE.findall(text or '')}


def numbers_backed(reply, evidence_text, comment=''):
    """Every number in the reply must appear in the fetched evidence (or in the comment itself)."""
    allowed = numbers(evidence_text) | numbers(comment)
    return all(n in allowed for n in numbers(reply))


def check_claim(*a, **k):
    """No paid AI in the main run: factual claims are flagged here and answered later by the
    free on-runner model in ai_reply.py (comments-ai workflow), using code-fetched data only."""
    return None
