"""Steps 2 and 3: find the player in each headline, merge the same story across
outlets, fact-check (official, or at least 2 reliable outlets), label, and score."""
import math, re
from collections import Counter, defaultdict
from datetime import datetime

import wiki
from common import get_logger, now

log = get_logger()

# ---------------------------------------------------------------- keywords
TRANSFER = re.compile(r"transfer|\bsign(s|ed|ing)?\b|\bdeal\b|\bloan|\bbid\b|\bmove\b|\bjoin(s|ed)?\b|\bagree|talks|target|linked|swoop|\bfee\b|here we go|medical|contract|release clause|approach|\boffer|\bexit\b|reunite|window|complete|u-turn|snub|pre-contract|free agent"
                      r"|fichaj|fichar|\bficha\b|traspaso|cesi[oó]n|cedido|oferta|mercado|acuerdo|renov|salida|negociaci|cl[aá]usula"
                      r"|calciomercato|trasferiment|acquist|prestito|offerta|trattativ|accordo|rinnov|cessione|firma|visite mediche"
                      r"|transfert|mercato|\bpr[eê]t\b|\boffre|\baccord|signe|prolong|d[eé]part|recrue"
                      r"|wechsel|verpflicht|leihe|ausgeliehen|angebot|einigung|vertrag|verl[aä]nger|abl[oö]se|abgang"
                      r"|overstap|huur|\bbod\b|akkoord|vertrekt|verlengt|transfervrij|aankoop|tekent", re.I)
OFFICIAL = re.compile(r"\bofficial(ly)?\b|\bconfirmed\b|confirms? (the |his )?(signing|deal|arrival|departure|transfer|move)|\bcomplete[sd]? (a |his |the )?(loan |permanent )?(move|transfer|switch|signing)|announce[sd]? (the )?(signing|arrival)|\bunveil|seals? .{0,40}(move|transfer|switch)|has signed|\bsigns for\b|signs (his )?(first|new) .{0,25}contract|oficial|ufficial|officiel|offiziell|officieel|is rond", re.I)
NOT_OFFICIAL = re.compile(r"approach|talks|interest|contact|\bbid\b|offer|target|linked|nothing ongoing|could|would|\?|den(y|ies)|reportedly|set to|close to", re.I)
ROUNDUP = re.compile(r"latest news, transfer rumours|gossip|round-?up|deals for \d|\blive\b|as it happened|every .* club|all you need to know|transfer window \d{4}|ratings|predicted", re.I)
DENIAL = re.compile(r"\bden(y|ies|ied)\b|no truth|nothing ongoing|no talks|not happening|no contact|not true|\bfake\b|nonsense|dismiss(es|ed) (the )?(reports?|rumou?rs?|links?)|shuts? down (rumou?rs?|reports?)|desmient|falso|smentit|smentisc|d[eé]ment|dementiert|ontkent", re.I)
PROGRESS = re.compile(r"\bagree[sd]?\b|contact|approach|\bata\b|cierra|amarra|chiude|\d+m .{0,25}deal|agreement|here we go|talks|advanced|negotiat|\bbid\b|\boffer|medical|close to|closing in|set to|personal terms|acuerdo|negociaci|oferta|trattativ|accordo|offerta|visite mediche|n[eé]gociation|\baccord|\boffre|verhandl|einigung|angebot|akkoord|onderhandel|\bbod\b", re.I)
MOVE_FOR = re.compile(r"greenlit|green light|bombshell|\bsign(ing)?\b|\bmove for\b|swoop|target|set to|close in|bid", re.I)
RENEW = re.compile(r"new (contract|deal)|(first|new) (professional )?contract|extends?|extension|renew|renov|rinnov|prolong|verl[aä]nger|verlengt", re.I)
DEBATE = re.compile(r"shock|snub|rival|u-turn|betray|\breturn|record|bargain|flop|\bfree\b|controvers|fury|furious|slam|war\b|hijack|stun", re.I)

# ---------------------------------------------------------------- clubs
# name -> (aliases, size 1-3, region tag). Size 3 = global giant.
CLUBS = {
    'Real Madrid': (['real madrid'], 3, 'es'), 'Barcelona': (['barcelona', 'barça', 'barca'], 3, 'es'),
    'Atletico Madrid': (['atletico', 'atlético', 'atleti'], 2, 'es'), 'Sevilla': (['sevilla'], 1, 'es'),
    'Villarreal': (['villarreal'], 1, 'es'), 'Real Betis': (['betis'], 1, 'es'), 'Real Sociedad': (['real sociedad'], 1, 'es'),
    'Athletic Club': (['athletic club', 'athletic bilbao'], 1, 'es'), 'Valencia': (['valencia'], 1, 'es'), 'Girona': (['girona'], 1, 'es'),
    'Manchester United': (['manchester united', 'man utd', 'man united'], 3, 'pl'), 'Manchester City': (['manchester city', 'man city'], 3, 'pl'),
    'Liverpool': (['liverpool'], 3, 'pl'), 'Arsenal': (['arsenal'], 3, 'pl'), 'Chelsea': (['chelsea'], 3, 'pl'),
    'Tottenham': (['tottenham', 'spurs'], 2, 'pl'), 'Newcastle': (['newcastle'], 2, 'pl'), 'Aston Villa': (['aston villa'], 2, 'pl'),
    'West Ham': (['west ham'], 1, 'pl'), 'Everton': (['everton'], 1, 'pl'), 'Brighton': (['brighton'], 1, 'pl'),
    'Nottingham Forest': (['nottingham forest', 'forest'], 1, 'pl'), 'Fulham': (['fulham'], 1, 'pl'), 'Crystal Palace': (['crystal palace'], 1, 'pl'),
    'Bournemouth': (['bournemouth'], 1, 'pl'), 'Brentford': (['brentford'], 1, 'pl'), 'Wolves': (['wolves', 'wolverhampton'], 1, 'pl'),
    'Sunderland': (['sunderland'], 1, 'pl'), 'Leeds': (['leeds'], 1, 'pl'), 'Burnley': (['burnley'], 1, 'pl'),
    'PSG': (['psg', 'paris saint-germain', 'paris sg', 'paris saint germain'], 3, 'fr'), 'Marseille': (['marseille', "l'om"], 1, 'fr'),
    'Lyon': (['lyon', "l'ol"], 1, 'fr'), 'Monaco': (['monaco'], 1, 'fr'), 'Lille': (['lille', 'losc'], 1, 'fr'),
    'Bayern Munich': (['bayern'], 3, 'de'), 'Dortmund': (['dortmund', 'bvb'], 2, 'de'), 'Leverkusen': (['leverkusen'], 2, 'de'),
    'RB Leipzig': (['leipzig'], 1, 'de'), 'Stuttgart': (['stuttgart'], 1, 'de'), 'Eintracht Frankfurt': (['frankfurt', 'eintracht'], 1, 'de'),
    'Juventus': (['juventus', 'juve'], 3, 'it'), 'Inter': (['inter milan', 'inter '], 2, 'it'), 'AC Milan': (['ac milan', 'milan'], 2, 'it'),
    'Napoli': (['napoli'], 2, 'it'), 'Roma': (['roma'], 1, 'it'), 'Lazio': (['lazio'], 1, 'it'), 'Atalanta': (['atalanta'], 1, 'it'),
    'Como': (['como'], 1, 'it'), 'Fiorentina': (['fiorentina'], 1, 'it'),
    'Torino': (['torino'], 1, 'it'), 'Bologna': (['bologna'], 1, 'it'), 'Genoa': (['genoa'], 1, 'it'), 'Udinese': (['udinese'], 1, 'it'),
    'Celta Vigo': (['celta'], 1, 'es'), 'Espanyol': (['espanyol'], 1, 'es'), 'Getafe': (['getafe'], 1, 'es'), 'Osasuna': (['osasuna'], 1, 'es'),
    'Mallorca': (['mallorca'], 1, 'es'), 'Rayo Vallecano': (['rayo vallecano', 'rayo'], 1, 'es'), 'Alaves': (['alaves', 'alavés'], 1, 'es'),
    'Werder Bremen': (['werder', 'bremen'], 1, 'de'), 'Freiburg': (['freiburg'], 1, 'de'), 'Hoffenheim': (['hoffenheim'], 1, 'de'),
    'Nice': (['ogc nice'], 1, 'fr'), 'Lens': (['rc lens'], 1, 'fr'), 'Rennes': (['rennes'], 1, 'fr'),
    'Besiktas': (['besiktas', 'beşiktaş'], 1, 'tr'), 'Red Star Belgrade': (['red star'], 1, 'rs'),
    'Benfica': (['benfica'], 1, 'pt'), 'Porto': (['porto'], 1, 'pt'), 'Sporting CP': (['sporting'], 1, 'pt'),
    'Ajax': (['ajax'], 1, 'nl'), 'PSV': (['psv'], 1, 'nl'), 'Feyenoord': (['feyenoord'], 1, 'nl'),
    'Club Brugge': (['club brugge', 'brugge'], 1, 'be'), 'Anderlecht': (['anderlecht'], 1, 'be'), 'Genk': (['genk'], 1, 'be'),
    'Gent': (['kaa gent', ' gent'], 1, 'be'), 'Antwerp': (['antwerp'], 1, 'be'), 'Standard Liege': (['standard'], 1, 'be'),
    'Galatasaray': (['galatasaray'], 1, 'tr'), 'Fenerbahce': (['fenerbahce', 'fenerbahçe'], 1, 'tr'),
    'Celtic': (['celtic'], 1, 'sco'), 'Rangers': (['rangers'], 1, 'sco'),
    'Al Hilal': (['al hilal', 'al-hilal'], 2, 'sa'), 'Al Nassr': (['al nassr', 'al-nassr'], 2, 'sa'), 'Al Ittihad': (['al ittihad', 'al-ittihad'], 1, 'sa'),
    'Inter Miami': (['inter miami'], 2, 'us'), 'LA Galaxy': (['la galaxy'], 1, 'us'),
    'Kaizer Chiefs': (['kaizer chiefs'], 1, 'za'), 'Orlando Pirates': (['orlando pirates'], 1, 'za'), 'Mamelodi Sundowns': (['sundowns'], 1, 'za'),
    'Mohun Bagan': (['mohun bagan'], 1, 'in'), 'East Bengal': (['east bengal'], 1, 'in'), 'Kerala Blasters': (['kerala blasters'], 1, 'in'),
}
_ALIAS = sorted(((a, c) for c, (al, _, _) in CLUBS.items() for a in al), key=lambda x: -len(x[0]))


def clubs_in(text):
    t = ' ' + text.lower() + ' '
    found = []
    for a, c in _ALIAS:
        if re.search(r'(?<![a-zà-ÿ])' + re.escape(a.strip()) + r'(?![a-zà-ÿ])', t) and c not in found:
            if c == 'AC Milan' and 'Inter' in found and 'ac milan' not in t:
                continue
            found.append(c)
            t = t.replace(a.strip(), ' ')
    return found


def club_of_label(label):
    c = clubs_in(label or '')
    return c[0] if c else None


# ---------------------------------------------------------------- names
STOP = set("""the a an and or of for to in on at by with from as is are was be but it its this that these those he she his her they their we you i
transfer transfers news latest live window january february summer deadline day rumours rumour gossip football soccer premier league liga serie bundesliga
eredivisie ligue champions europa cup fa efl mls saudi pro world club fifa uefa england english spain spanish italy italian france french germany german
belgium belgian netherlands dutch brazil brazilian argentina portugal real madrid united city fc cf afc boss manager coach star striker winger midfielder
defender goalkeeper keeper forward goal.com uganda uk us india scoutcenter albion hove juniors player players fans club clubs report reports exclusive breaking official confirmed here we go what why how who when
where will would could should can may might must new first last next year years month months week weeks day days one two three euros million m bn
mercato fichajes calciomercato transfert wechsel sport sky bbc espn goal marca as gazzetta equipe kicker voetbalkrant romano fabrizio mr ex former
monday tuesday wednesday thursday friday saturday sunday watch video analysis opinion column podcast quiz ratings player's update updates talks deal
el la los las le les der die das de del du des het een van il lo gli un une et y e o und oder en op se si no non nicht niet
""".split())
PARTICLES = {'de', 'van', 'der', 'den', 'da', 'dos', 'das', 'di', 'del', 'la', 'le', 'ten', 'von', 'el', 'al', 'bin', 'ter', 'du'}
TOKEN = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿĀ-ž][A-Za-zÀ-ÖØ-öø-ÿĀ-ž'’\-\.]*")


def name_candidates(title):
    t = title
    for a, _ in _ALIAS:  # blank out club names so they are not read as people
        t = re.sub(r'(?i)(?<![a-zà-ÿ])' + re.escape(a.strip()) + r'(?![a-zà-ÿ])', ' | ', t)
    words = re.findall(r"\||[^\s|,;:!?\"“”‘()\[\]]+", t)
    spans, cur = [], []
    for w in words:
        w2 = re.sub(r"^['’\"]|['’](s)?$|[\.\-]$", '', w)
        if w == '|' or not w2:
            if cur: spans.append(cur); cur = []
            continue
        if w2[0].isupper() and w2.lower() not in STOP:
            cur.append(w2)
        elif cur and w2.lower() in PARTICLES:
            cur.append(w2)
        else:
            if cur: spans.append(cur); cur = []
    if cur: spans.append(cur)
    out = []
    for s in spans:
        while s and s[-1].lower() in PARTICLES:
            s = s[:-1]
        if 1 <= len(s) <= 4 and not all(w.isupper() and len(w) <= 3 for w in s):
            out.append(' '.join(s))
    return out


def resolve_players(items, max_lookups=90):
    """Attach `player` (Wikidata info) to each item when a footballer is named."""
    cand = Counter()
    per_item = []
    for it in items:
        c = name_candidates(it['title']) if TRANSFER.search(it['title'] + ' ' + it['summary'][:200]) else []
        per_item.append(c)
        for n in set(c):
            cand[n] += 1 + (it['tier'] == 1)
    resolved, surname = {}, defaultdict(set)
    multi = [n for n, _ in cand.most_common() if ' ' in n]
    single = [n for n, _ in cand.most_common() if ' ' not in n and len(n) > 3]
    found = wiki.find_players(multi[:max_lookups])
    for n in multi[:max_lookups]:
        p = found.get(n)
        if p:
            resolved[n] = p
            surname[n.split()[-1].lower()].add(p['qid'])
    singles_left = []
    for n in single[:max_lookups // 2]:
        qs = surname.get(n.lower())
        if qs and len(qs) == 1:  # surname of a player already named in full elsewhere
            q = next(iter(qs))
            resolved[n] = next(p for p in resolved.values() if p['qid'] == q)
        elif cand[n] >= 2:
            singles_left.append(n)
    for n, p in wiki.find_players(singles_left).items():
        if p['name'].lower() == n.lower():  # mononyms only (Endrick, Rodrygo)
            resolved[n] = p
    wiki.save_cache()
    for it, c in zip(items, per_item):
        hits = [resolved[n] for n in c if n in resolved]
        hits = [h for h in hits if not h.get('manager')]
        it['player'] = hits[0] if hits else None
    log.info('players found in %d/%d items', sum(1 for i in items if i['player']), len(items))


# ---------------------------------------------------------------- stories

def build_stories(items, cfg, history):
    rel = [i for i in items if i.get('player') and TRANSFER.search(i['title'] + ' ' + i['summary'][:200])
           and not ROUNDUP.search(i['title']) and len(name_candidates(i['title'])) < 3]
    groups = defaultdict(list)
    for it in rel:
        groups[it['player']['qid']].append(it)
    stories, t_now = [], now()
    for qid, its in groups.items():
        p = its[0]['player']
        text_all = ' '.join(i['title'] for i in its)
        sources = {}
        for i in sorted(its, key=lambda i: i['published']):
            k = 'romano' if i['source_key'] == 'romano' else i['source_key']
            sources.setdefault(k, i)  # earliest item per outlet
        reliable = [s for s in sources.values() if s['tier'] == 1]

        # clubs
        now_clubs = [c for c in (club_of_label(l) for l in p.get('clubs_now', [])) if c]
        mentioned = Counter(c for i in its for c in clubs_in(i['title']))
        others = [c for c, _ in mentioned.most_common() if c not in now_clubs]
        renewal = bool(RENEW.search(text_all)) and (not others or not now_clubs)
        dest = (now_clubs[0] if renewal and now_clubs else (others[0] if others else None))
        if renewal and not now_clubs:
            now_clubs = [dest] if dest else []
        from_club = now_clubs[0] if now_clubs else (p.get('clubs_now') or [None])[0]

        official_hits = [i for i in its if i['tier'] == 1 and OFFICIAL.search(i['title']) and not NOT_OFFICIAL.search(i['title'])]
        # a denial only counts if it is about THIS move: it must name the destination club
        # (a denial about another club, e.g. "agent denies Celta deal", is not a denial of a Man Utd story)
        denial_hits = [i for i in its if i['tier'] == 1 and DENIAL.search(i['title']) and dest
                       and dest in clubs_in(i['title'])]
        if denial_hits and any(i['tier'] == 1 and not DENIAL.search(i['title']) and dest in clubs_in(i['title'])
                               and (PROGRESS.search(i['title']) or MOVE_FOR.search(i['title']))
                               and i['published'] > min(d['published'] for d in denial_hits) for i in its):
            denial_hits = []  # a newer reliable report says the move is on: not FAKE
        if official_hits:
            status, evidence = 'OFFICIAL', official_hits
        elif denial_hits:
            status, evidence = 'FAKE', denial_hits
        elif any(PROGRESS.search(i['title']) for i in its):
            status, evidence = 'DEAL NOT DONE', [i for i in its if PROGRESS.search(i['title'])]
        else:
            status, evidence = 'RUMOUR', its

        # fact check: official (from a reliable outlet) or >= N reliable outlets
        n_rel = len(reliable)
        verified = (status == 'OFFICIAL' and bool(official_hits)) or n_rel >= cfg['min_reliable_outlets']
        reason = f'{status.lower()}, {n_rel} reliable outlet(s): ' + ', '.join(s['outlet'] for s in reliable)


        latest = max(datetime.fromisoformat(i['published']) for i in its)
        age_h = (t_now - latest).total_seconds() / 3600

        # --- score (0-100)
        s_out = 30 * min(len(sources), 5) / 5
        s_fresh = 20 * math.exp(-age_h / 12)
        sizes = [CLUBS[c][1] for c in set(now_clubs + others[:2]) if c in CLUBS]
        s_size = 7.5 * (max(sizes) / 3 if sizes else 0) + 7.5 * min(1, p['sitelinks'] / 90)
        s_status = {'OFFICIAL': 10, 'FAKE': 9, 'DEAL NOT DONE': 8, 'RUMOUR': 5}[status]
        regions = {CLUBS[c][2] for c in set(now_clubs + others[:2]) if c in CLUBS}
        nat = set(p.get('nat_qids', []))
        s_aud = 4 + 3 * ('pl' in regions) + 3 * bool(regions & {'in', 'us', 'za'} or nat & {'Q668', 'Q30', 'Q258', 'Q145', 'Q21', 'Q22', 'Q25', 'Q26'})
        s_aud += 2 * (status in ('RUMOUR', 'FAKE'))  # "real or fake" format
        rivals = sum(1 for c in set(now_clubs + others[:1]) if c in CLUBS and CLUBS[c][1] >= 2) >= 2
        s_deb = min(10, 4 * rivals + 3 * bool(DEBATE.search(text_all)) + 2 * (status in ('FAKE', 'DEAL NOT DONE')) + 2 * (p['sitelinks'] > 60))
        score = round(s_out + s_fresh + s_size + s_status + min(s_aud, 10) + s_deb, 1)

        recent = history.get(p['name'].lower())
        cooled = recent is None or (t_now - datetime.fromisoformat(recent)).total_seconds() > cfg['repeat_player_cooldown_hours'] * 3600

        stories.append({
            'id': f"{qid}-{status.replace(' ', '_').lower()}-{latest.strftime('%Y%m%d')}",
            'player': p, 'status': status, 'verified': verified, 'check_reason': reason,
            'dest': dest, 'from_club': from_club, 'renewal': renewal, 'now_clubs': now_clubs,
            'sources': [{'outlet': s['outlet'], 'title': s['title'], 'link': s['link'], 'published': s['published'],
                         'lang': s['lang'], 'tier': s['tier']} for s in sources.values()],
            'evidence': [{'outlet': e['outlet'], 'title': e['title']} for e in evidence[:3]],
            'latest': latest.isoformat(), 'age_hours': round(age_h, 1),
            'score': score, 'score_parts': {'outlets': round(s_out, 1), 'fresh': round(s_fresh, 1), 'size': round(s_size, 1),
                                            'status': s_status, 'audience': min(s_aud, 10), 'debate': s_deb},
            'cooldown_ok': cooled,
        })
    stories.sort(key=lambda s: s['score'], reverse=True)
    log.info('%d stories; %d pass fact check', len(stories), sum(s['verified'] for s in stories))
    return stories
