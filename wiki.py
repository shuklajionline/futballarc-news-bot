"""Wikidata (who is this player?) and Wikimedia Commons (free-licence photo + credit)."""
import re, threading, time
from html import unescape

from common import STATE, get_logger, http_get, read_json, write_json

log = get_logger()
WD = 'https://www.wikidata.org/w/api.php'
COMMONS = 'https://commons.wikimedia.org/w/api.php'
FOOTBALLER = 'Q937857'
CACHE_F = STATE / 'wikidata_cache.json'
_cache = read_json(CACHE_F, {'search': {}, 'entity': {}})

# Only these licences are allowed (task rule). Anything else is skipped.
OK_LICENCE = re.compile(r'^(CC BY(-SA)? \d(\.\d)?( [a-z-]+)?|CC0( 1\.0)?|Public domain|PD.*)$', re.I)
BAD_CREDIT = re.compile(r'getty|afp|reuters|associated press|\bap photo|\bepa\b|pa images|shutterstock|imago|alamy|press ?association', re.I)


def save_cache():
    write_json(CACHE_F, _cache)


_lock = threading.Lock()
_last = [0.0]


def _api(url, params):
    """Polite, serial API call: at most ~2 requests/second, honours Retry-After."""
    params = {**params, 'format': 'json', 'formatversion': 2}
    for attempt in range(4):
        with _lock:
            wait = 0.5 - (time.time() - _last[0])
            if wait > 0:
                time.sleep(wait)
            _last[0] = time.time()
        try:
            r = http_get(url, params=params)
            if r.status_code == 429 or 'maxlag' in r.text[:200]:
                ra = min(int(r.headers.get('Retry-After', 10) or 10), 90)
                log.info('wiki rate limit, waiting %ss', ra)
                time.sleep(ra); continue
            r.raise_for_status()
            j = r.json()
            if isinstance(j, dict) and 'error' in j:
                log.info('wiki api said %s, retrying', j['error'].get('code'))
                time.sleep(8 * (attempt + 1)); continue
            return j
        except Exception as e:
            log.warning('wiki api error %s', e)
            time.sleep(2)
    return None  # failed: callers must not cache this as 'not found'


def _claims(ent, prop):
    return ent.get('claims', {}).get(prop, [])


def _qid(stmt):
    v = stmt.get('mainsnak', {}).get('datavalue', {}).get('value')
    return v.get('id') if isinstance(v, dict) else None


def _get_entities(qids, props):
    out = {}
    qids = [q for q in dict.fromkeys(qids) if q]
    step = 50 if props == 'labels' else 20
    for i in range(0, len(qids), step):
        data = _api(WD, {'action': 'wbgetentities', 'ids': '|'.join(qids[i:i + step]), 'props': props, 'languages': 'en'}) or {}
        out.update(data.get('entities') or {})
    return out


def _build(ents):
    """Turn raw Wikidata entities into small player records (cached)."""
    club_ids = []
    for ent in ents.values():
        for s in _claims(ent, 'P54') + _claims(ent, 'P1532') + _claims(ent, 'P27'):
            club_ids.append(_qid(s))
    labels = {q: e.get('labels', {}).get('en', {}).get('value', q) for q, e in _get_entities(club_ids, 'labels').items()}
    for qid, ent in ents.items():
        occ = {_qid(s) for s in _claims(ent, 'P106')}
        info = {'_t': time.time(), 'qid': qid, 'footballer': FOOTBALLER in occ,
                'name': ent.get('labels', {}).get('en', {}).get('value', ''),
                'sitelinks': len(ent.get('sitelinks', {}))}
        if info['footballer']:
            cur = []  # current club(s): P54 with no end date, latest start first
            for s in _claims(ent, 'P54'):
                q = s.get('qualifiers', {})
                if 'P582' in q:
                    continue
                start = (q.get('P580') or [{}])[0].get('datavalue', {}).get('value', {}).get('time', '')
                cur.append((start, _qid(s)))
            cur.sort(reverse=True)
            nat = [_qid(s) for s in _claims(ent, 'P1532')] or [_qid(s) for s in _claims(ent, 'P27')]
            info['clubs_now'] = [labels.get(c[1], '') for c in cur]
            info['nationality'] = [labels.get(n, '') for n in nat]
            info['nat_qids'] = nat
            born = next((s.get('mainsnak', {}).get('datavalue', {}).get('value', {}).get('time', '') for s in _claims(ent, 'P569')), '')
            yob = int(born[1:5]) if re.match(r'^\+\d{4}', born or '') else 0
            # managers/coaches are also 'footballers' on Wikidata: skip older ones with a coaching occupation
            info['manager'] = bool(occ & {'Q628099', 'Q41583'}) and yob and yob < time.gmtime().tm_year - 36
            info['p18'] = [v for v in (s.get('mainsnak', {}).get('datavalue', {}).get('value') for s in _claims(ent, 'P18')) if v]
        _cache['entity'][qid] = info


def _fresh(qid):
    c = _cache['entity'].get(qid)
    return c if c and time.time() - c.get('_t', 0) < 5 * 86400 else None


WP = 'https://en.wikipedia.org/w/api.php'


def _titles_to_qids(names):
    """Resolve up to 50 names per request via English Wikipedia titles
    (follows redirects and fixes capitals), giving Wikidata ids."""
    out = {}
    for i in range(0, len(names), 50):
        chunk = names[i:i + 50]
        data = _api(WP, {'action': 'query', 'titles': '|'.join(chunk), 'redirects': 1, 'prop': 'pageprops',
                         'ppprop': 'wikibase_item|disambiguation'})
        if data is None:
            return None
        q = data.get('query', {})
        back = {n: n for n in chunk}
        for m in q.get('normalized', []) + q.get('redirects', []):
            for n, t in list(back.items()):
                if t == m['from']:
                    back[n] = m['to']
        title_q = {}
        for pg in q.get('pages', []):
            pp = pg.get('pageprops', {})
            if 'disambiguation' not in pp and pp.get('wikibase_item'):
                title_q[pg['title']] = pp['wikibase_item']
        for n, t in back.items():
            out[n] = title_q.get(t)
    return out


def find_players(names):
    """Batch lookup: {name: player record} for every name that is a footballer."""
    names = list(dict.fromkeys(names))
    todo = [n for n in names if n.lower() not in _cache['search']]
    if todo:
        m = _titles_to_qids(todo)
        if m is not None:
            need = [q for q in m.values() if q and not _fresh(q)]
            if need:
                _build(_get_entities(need, 'claims|sitelinks|labels'))
            for n, q in m.items():
                _cache['search'][n.lower()] = q if q and (_cache['entity'].get(q) or {}).get('footballer') else None
    stale = [q for q in (_cache['search'].get(n.lower()) for n in names) if q and not _fresh(q)]
    if stale:
        _build(_get_entities(stale, 'claims|sitelinks|labels'))
    save_cache()
    out = {}
    for n in names:
        q = _cache['search'].get(n.lower())
        if q and (_cache['entity'].get(q) or {}).get('footballer'):
            out[n] = _cache['entity'][q]
    return out


def find_player(name):
    return find_players([name]).get(name)


# ---------------- Commons photos ----------------

def _imageinfo(titles):
    data = _api(COMMONS, {'action': 'query', 'titles': '|'.join(titles), 'prop': 'imageinfo',
                          'iiprop': 'url|size|extmetadata|mime', 'iiurlwidth': 1600})
    return (data or {}).get('query', {}).get('pages', [])


def _meta(ii, k):
    return unescape(re.sub(r'<[^>]+>', '', (ii.get('extmetadata', {}).get(k) or {}).get('value', ''))).strip()


def photo_candidates(player):
    c = _cache.setdefault('photos', {}).get(player['qid'])
    if c and time.time() - c['_t'] < 86400 and c['ok']:
        return c['ok'], c['rej']
    ok, rej = _photo_candidates(player)
    if len(ok) < 2:
        o_ok, o_rej = openverse_candidates(player, {c['url'] for c in ok})
        ok += o_ok; rej += o_rej
    _cache['photos'][player['qid']] = {'_t': time.time(), 'ok': ok, 'rej': rej}
    return ok, rej


def _photo_candidates(player):
    name = player['name']
    surname = name.split()[-1].lower()
    titles = ['File:' + t for t in player.get('p18', [])]
    for q in (f'intitle:"{name}"', f'intitle:"{name.split()[-1]}" {name.split()[0]}'):
        data = _api(COMMONS, {'action': 'query', 'list': 'search', 'srnamespace': 6, 'srlimit': 25, 'srsearch': q})
        titles += [s['title'] for s in (data or {}).get('query', {}).get('search', [])]
        if len(titles) >= 8:
            break
    seen, out = set(), []
    for i in range(0, len(titles), 20):
        for p in _imageinfo(titles[i:i + 20]):
            t = p.get('title', '')
            if t in seen or not p.get('imageinfo'):
                continue
            seen.add(t)
            ii = p['imageinfo'][0]
            lic = _meta(ii, 'LicenseShortName')
            artist = re.sub(r'\s+', ' ', _meta(ii, 'Artist'))[:60] or 'Unknown'
            credit = _meta(ii, 'Credit')
            reason = None
            if not OK_LICENCE.match(lic):
                reason = f'licence {lic!r} not allowed'
            elif BAD_CREDIT.search(artist + ' ' + credit):
                reason = 'press/agency photo'
            elif ii.get('mime') not in ('image/jpeg', 'image/png'):
                reason = 'not jpeg/png'
            elif min(ii.get('width', 0), ii.get('height', 0) * 0.8) < 600:
                reason = 'too small'
            elif surname not in unescape(t).lower().replace('_', ' '):
                reason = 'name not in file title'
            year = re.search(r'(19|20)\d\d', _meta(ii, 'DateTimeOriginal') or _meta(ii, 'DateTime') or '')
            out.append({'title': t, 'url': ii.get('thumburl') or ii['url'], 'width': ii.get('thumbwidth') or ii['width'],
                        'height': ii.get('thumbheight') or ii['height'], 'page': ii.get('descriptionurl'),
                        'licence': lic, 'artist': artist, 'year': int(year.group(0)) if year else 0,
                        'is_p18': t[5:] in player.get('p18', []), 'reject': reason, 'source': 'Wikimedia Commons'})
    ok = [c for c in out if not c['reject']]
    # newest photo first (kits change); the curated Wikidata image gets a small bonus
    # a "(cropped)" portrait usually shows just the player
    ok.sort(key=lambda c: (c['year'] + (1 if c['is_p18'] else 0) + (0.5 if 'cropped' in c['title'].lower() else 0),
                           c['height'] >= c['width'], c['width']), reverse=True)
    return ok, [c for c in out if c['reject']]


# ---------------- Openverse (Flickr and other CC sources) ----------------
OV_LIC = {'by': 'CC BY', 'by-sa': 'CC BY-SA', 'cc0': 'CC0', 'pdm': 'Public Domain Mark'}


def openverse_candidates(player, seen_urls=()):
    name = player['name']
    surname = name.split()[-1].lower()
    try:
        r = http_get('https://api.openverse.org/v1/images/', params={'q': name, 'license': 'by,by-sa,cc0,pdm',
                                                                        'page_size': 20, 'mature': 'false'})
        r.raise_for_status()
        res = r.json().get('results', [])
    except Exception as e:
        log.warning('openverse failed: %s', e)
        return [], []
    ok, rej = [], []
    for x in res:
        lic = (x.get('license') or '').lower()
        title = x.get('title') or ''
        creator = (x.get('creator') or 'Unknown')[:60]
        text = ' '.join([title, ' '.join(t.get('name', '') for t in x.get('tags') or [])]).lower()
        c = {'title': title, 'url': x.get('url'), 'width': x.get('width') or 0, 'height': x.get('height') or 0,
             'page': x.get('foreign_landing_url'), 'licence': (OV_LIC.get(lic, lic.upper()) + ' ' + (x.get('license_version') or '')).strip(),
             'artist': creator, 'year': 0, 'is_p18': False, 'reject': None,
             'source': (x.get('source') or x.get('provider') or 'Openverse').title(), 'found_via': 'Openverse'}
        if x.get('url') in seen_urls or 'wikimedia' in (x.get('source') or ''):
            continue  # Commons files were already checked above
        if lic not in OV_LIC:
            c['reject'] = f'licence {lic} not allowed'
        elif BAD_CREDIT.search(creator + ' ' + title + ' ' + (x.get('attribution') or '')):
            c['reject'] = 'press/agency photo'
        elif surname not in text:
            c['reject'] = 'player not named in title/tags'
        elif c['width'] and min(c['width'], c['height'] * 0.8) < 600:
            c['reject'] = 'too small'
        (rej if c['reject'] else ok).append(c)
    return ok, rej
