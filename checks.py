"""The three-check rule for FAKE and OFFICIAL (a wrong FAKE or OFFICIAL is the
worst mistake this bot can make).

  check 1  first time the story is seen: needs real evidence (FAKE: a direct denial
           from the player, club, agent or a top reporter; OFFICIAL: a reliable
           outlet reporting it as official/confirmed/completed)
  check 2  a later run, at least 30 minutes after check 1: the story is looked at
           again in fresh news; anything newer that contradicts it fails it
  check 3  right before posting: a fresh Google News search for the player;
           the post goes out only if nothing newer contradicts it

If a check fails or the evidence is thin, the story is NOT posted as FAKE/OFFICIAL:
it drops to RUMOUR (only if 2+ reliable outlets carry it) or is skipped.
Every check is written to state/checks.json and logs/decisions.jsonl."""
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from urllib.parse import quote

import rank
from common import STATE, get_logger, http_get, log_event, now, read_json, write_json

log = get_logger()
CHECKS_F = STATE / 'checks.json'
STRICT = ('FAKE', 'OFFICIAL')
GAP = timedelta(minutes=30)

RELIABLE = re.compile(r"BBC|Sky Sports|Guardian|ESPN|\bGoal\b|Marca|Diario AS|\bAS\b|Gazzetta|L'[ÉE]quipe|Kicker|Voetbalkrant|"
                      r"The Athletic|Reuters|Associated Press|Telegraph|The Times|Independent|Romano|Di Marzio|Sport1|Bild|"
                      r"Mundo Deportivo|Corriere dello Sport|Sky Sport|RMC|De Telegraaf|Het Laatste Nieuws|Sporza", re.I)
DENIER = re.compile(r"Romano|Di Marzio|Plettenberg|Ornstein|\bclub\b|statement|agent|himself|\bcamp\b|representatives|"
                    r"insists|says|slams|responds|rules out|nothing ongoing|no truth", re.I)
CONTRA_FAKE = re.compile(r"here we go|greenlit|green light|bombshell|set to sign|close to|closing in|talks|bid|\bagreed\b|agreement reached|\bofficial\b|confirmed|complete[sd]? (move|transfer|signing)|"
                         r"signs for|has signed|medical", re.I)


def load():
    return read_json(CHECKS_F, {})


def save(c):
    write_json(CHECKS_F, c)


def key(story):
    return f"{story['player']['qid']}|{story['status']}|{story['dest'] or '-'}"


def _contradicts(label, titles_with_src, since=None):
    """Return the items (outlet, title, date) that contradict `label`."""
    bad = []
    for outlet, title, pub in titles_with_src:
        if since and pub and pub < since:
            continue
        if not RELIABLE.search(outlet):
            continue
        if label == 'FAKE' and CONTRA_FAKE.search(title) and not rank.DENIAL.search(title):
            bad.append((outlet, title, pub))
        if label == 'OFFICIAL' and rank.DENIAL.search(title):
            bad.append((outlet, title, pub))
    return bad


def _story_titles(story):
    return [(s['outlet'], s['title'], s['published']) for s in story['sources']] + \
           [(e['outlet'], e['title'], None) for e in story['evidence']]


def check1_evidence(story):
    if story['status'] == 'FAKE':
        ev = [e for e in story['evidence'] if DENIER.search(e['title'] + ' ' + e['outlet'])]
        return bool(ev), ev
    ev = story['evidence']  # OFFICIAL evidence = reliable outlets' official headlines
    return bool(ev), ev


def progress(stories, dry=False):
    """Advance checks 1 and 2 for this run's stories. Returns {key: state} where
    state is 'passed' (checks 1+2 done), 'waiting', or 'failed'."""
    c, t, out = load(), now(), {}
    for s in stories:
        if s['status'] not in STRICT or not s['verified']:
            continue
        k = key(s)
        rec = c.setdefault(k, {'player': s['player']['name'], 'label': s['status'], 'state': 'waiting', 'checks': []})
        if rec['state'] in ('passed', 'failed', 'posted'):
            out[k] = rec['state']; continue
        n = len(rec['checks'])
        titles = _story_titles(s)
        if n == 0:
            ok, ev = check1_evidence(s)
            rec['checks'].append({'n': 1, 'at': t.isoformat(), 'ok': ok,
                                  'sources': [f"{e['outlet']}: {e['title']}" for e in ev] or ['no direct denial/confirmation found']})
            if not ok:
                rec['state'] = 'failed'
        elif n == 1 and t - datetime.fromisoformat(rec['checks'][0]['at']) >= GAP:
            bad = _contradicts(s['status'], titles, since=rec['checks'][0]['at'])
            rec['checks'].append({'n': 2, 'at': t.isoformat(), 'ok': not bad,
                                  'sources': [f"{o}: {ti}" for o, ti, _ in titles[:8]],
                                  'contradicted_by': [f"{o}: {ti}" for o, ti, _ in bad]})
            rec['state'] = 'passed' if not bad else 'failed'
        last = rec['checks'][-1]
        log_event('fact_check', key=k, player=rec['player'], label=rec['label'], check=last['n'], ok=last['ok'],
                  sources=last.get('sources'), contradicted_by=last.get('contradicted_by'), dry_run=dry)
        out[k] = rec['state']
    if not dry:
        save(c)
    return out


def google_news(player_name):
    url = ('https://news.google.com/rss/search?q=' + quote(f'"{player_name}" when:1d') +
           '&hl=en-GB&gl=GB&ceid=GB:en')
    try:
        root = ET.fromstring(http_get(url).content)
    except Exception as e:
        log.warning('check 3 search failed: %s', e)
        return None
    out = []
    for it in root.iter('item'):
        src = it.find('source')
        outlet = (src.text or '') if src is not None else ''
        title = re.sub(r'\s+-\s+[^-]+$', '', it.findtext('title') or '')
        out.append((outlet, title, None))
    return out


def check3(item):
    """Right before posting. Returns (ok, detail)."""
    label = item['status_label']
    if label not in STRICT:
        return True, 'not needed'
    c = load()
    rec = c.get(item['check_key'])
    if not rec or rec['state'] != 'passed':
        return False, 'checks 1-2 not passed'
    found = google_news(item['player'])
    if found is None:
        ok, bad = False, []  # search failed: evidence is thin -> don't post now
    else:
        bad = _contradicts(label, [f for f in found if item['player'].split()[-1].lower() in f[1].lower()])
        ok = not bad
    rec['checks'].append({'n': 3, 'at': now().isoformat(), 'ok': ok,
                          'sources': [f'{o}: {t}' for o, t, _ in (found or [])[:8]] or ['search failed'],
                          'contradicted_by': [f'{o}: {t}' for o, t, _ in bad]})
    rec['state'] = 'passed' if ok else 'failed'
    save(c)
    log_event('fact_check', key=item['check_key'], player=item['player'], label=label, check=3, ok=ok,
              sources=rec['checks'][-1]['sources'], contradicted_by=rec['checks'][-1]['contradicted_by'])
    return ok, ('clear' if ok else 'contradicted or search failed')


def mark_posted(check_key):
    c = load()
    if check_key in c:
        c[check_key]['state'] = 'posted'; save(c)
