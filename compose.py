"""Step 4a + 5: on-image headline text and the Instagram caption."""
import json, re
from datetime import datetime

from common import IST, get_logger, secret

log = get_logger()
YEL, WHITE = (255, 214, 10), (255, 255, 255)
EN_ORDER = ['BBC Sport', 'Sky Sports', 'The Guardian', 'ESPN', 'Goal']


def short_club(c):
    return {'Manchester United': 'MAN UTD', 'Manchester City': 'MAN CITY', 'Bayern Munich': 'BAYERN',
            'Atletico Madrid': 'ATLETICO', 'Nottingham Forest': 'FOREST', 'Tottenham': 'SPURS'}.get(c, (c or '').upper())


def _day(iso):
    return datetime.fromisoformat(iso).astimezone(IST).strftime('%d %b').lstrip('0')


def source_names(story, n=2):
    src = sorted(story['sources'], key=lambda s: (s['tier'], s['published']))
    names = []
    for s in src:
        o = 'Fabrizio Romano' if s['outlet'].startswith('Fabrizio Romano') else s['outlet']
        if o not in names:
            names.append(o)
    return names[:n]


def english_line(story):
    en = [s for s in story['sources'] if s['lang'] == 'en']
    en.sort(key=lambda s: EN_ORDER.index(s['outlet']) if s['outlet'] in EN_ORDER else 9)
    for s in en:
        t = re.sub(r'\s*[|\u2013\u2014-]\s*(BBC|Sky|ESPN|Goal|Guardian).*$', '', s['title'])
        t = re.sub(r'^(transfer news|transfer centre|done deal|official|breaking|exclusive|transfer hijack|[A-Za-z ]{3,20} latest)\s*[:!\-]\s*', '', t, flags=re.I)
        if 20 <= len(t) <= 140:
            return t.rstrip('.') + '.'
    return None


def headline(story):
    p, st, dest = story['player'], story['status'], story['dest']
    name = p['name'].upper()
    D = short_club(dest) if dest else ''
    if story['renewal'] and dest:
        action = f'NEW {D} DEAL'
    elif st == 'OFFICIAL':
        action = f'JOINS {D}' if dest else 'DEAL CONFIRMED'
    elif st == 'DEAL NOT DONE':
        # "agreed" only when Romano says here we go, or 2+ outlets say agreed
        ag = {e['outlet'] for e in story['evidence'] if re.search(r'\bagreed\b|agreement reached|\baccord trouv|acuerdo cerrado|akkoord bereikt|einigung erzielt', e['title'], re.I)}
        agreed = len(ag) >= 2 or any(re.search(r'here we go', e['title'], re.I) for e in story['evidence'])
        action = (f'{D} DEAL AGREED' if agreed else f'{D} TALKS ON') if dest else 'TALKS ON'
    elif st == 'FAKE':
        action = f'{D} MOVE DENIED' if dest else 'MOVE DENIED'
    else:
        action = f'LINKED WITH {D}' if dest else 'TRANSFER TALK'
    day = _day(story['latest'])
    sub = [plain_line(story), f"Source: {', '.join(source_names(story))}, {day}"]
    return [(name, YEL), (action, WHITE)], sub


def fallback_sentence(story):
    p, d = story['player']['name'], story['dest']
    o = source_names(story, 1)[0]
    return {'OFFICIAL': f'{o} reports the {p} move is confirmed.',
            'DEAL NOT DONE': f'{o} says talks over {p}' + (f' and {d}' if d else '') + ' are ongoing.',
            'FAKE': f'{o} reports the {p} story has been denied.',
            'RUMOUR': f'{o} reports interest in {p}' + (f' from {d}' if d else '') + '.'}[story['status']]


def _tag(s):
    words = re.sub(r'[^A-Za-z0-9 ]', '', s or '').split()
    return '#' + ''.join(w[:1].upper() + w[1:] for w in words)


def hashtags(story):
    p = story['player']['name']
    club = story['dest'] or story['from_club']
    import unicodedata
    plain = unicodedata.normalize('NFKD', p).encode('ascii', 'ignore').decode()
    tags = [_tag(plain), _tag(club) if club else '#Football',
            '#TransferNews', '#FootballNews', '#TheFootballArc']
    out = []
    for t in tags + ['#Football', '#Transfers', '#FootballTransfers']:
        if len(t) > 2 and t.lower() not in [o.lower() for o in out]:
            out.append(t)
    return out[:5]


def template_caption(story):
    p, st, dest = story['player']['name'], story['status'], story['dest']
    frm = story['from_club']
    fan = dest or frm or 'football'
    first = {'OFFICIAL': f'{p} transfer news: it\u2019s official' + (f', {dest} got their man \u2705' if dest and not story['renewal'] else ' \u2705'),
             'DEAL NOT DONE': f'{p} transfer news: close, but it\u2019s NOT done yet \u23f3',
             'RUMOUR': f'{p} transfer rumour: real or fake? \U0001f440',
             'FAKE': f'{p} transfer story: FAKE. It\u2019s been shot down \u274c'}[st]
    if story['renewal'] and st == 'OFFICIAL':
        first = f'{p} transfer news: it\u2019s official, he\u2019s staying at {dest or frm} \u2705'
    q = {'OFFICIAL': ('Future superstar or too much hype? Be honest \U0001f447' if story['renewal']
                      else 'Smart business or a mistake? Be honest \U0001f447'),
         'DEAL NOT DONE': 'Gets done or falls apart at the last minute? \U0001f447',
         'RUMOUR': f'Would you want {p} at {dest}? Yes or no \U0001f447' if dest else 'Real or fake? Drop your call \U0001f447',
         'FAKE': 'Did you fall for it? Be honest \U0001f447'}[st]
    return first, q, send_line(fan)


def send_line(club):
    art = 'an' if club[:1].upper() in 'AEIOU' else 'a'
    return f'Send this to {art} {club} fan \U0001f4e9'


def claude_caption(story, cfg):
    """Optional: ask Claude for a fan-voice hook/body/question. Facts come only from
    the headlines we pass in; source, credit and hashtags are added by us, not Claude."""
    key = secret('ANTHROPIC_API_KEY')
    if not key:
        log.info('caption: no ANTHROPIC_API_KEY, using template'); return None
    try:
        import anthropic
    except ImportError:
        log.warning('caption: pip install anthropic to use Claude; using template'); return None
    facts = {'player': story['player']['name'], 'status_label': story['status'], 'destination_club': story['dest'],
             'current_club': story['from_club'], 'headlines': [f"{s['outlet']}: {s['title']}" for s in story['sources'][:6]]}
    schema = {'type': 'object', 'additionalProperties': False, 'required': ['hook', 'body', 'question', 'send_to_fans_of'],
              'properties': {'hook': {'type': 'string'}, 'body': {'type': 'string'}, 'question': {'type': 'string'},
                             'send_to_fans_of': {'type': 'string'}}}
    prompt = ("You write Instagram captions for The Football Arc, a football news page for fans in India, the UK, "
              "the US and South Africa. Write like a real fan, short and punchy, no corporate or AI-sounding phrasing, "
              "no em dashes. Use ONLY the facts in these headlines; do not add fees, dates, quotes or claims that are not "
              "in them. The status label is decided already and must not be contradicted.\n"
              "hook: one line under 90 characters that starts with the player's name and includes the word 'transfer'.\n"
              "body: one or two short sentences saying what the outlets report, credited to them by name.\n"
              "question: one question that splits fans, under 80 characters.\n"
              "send_to_fans_of: one club name from the facts.\n\nFacts:\n" + json.dumps(facts, ensure_ascii=False))
    try:
        client = anthropic.Anthropic(api_key=key)
        resp = client.beta.messages.create(
            model=cfg['caption']['model'], max_tokens=4000,
            betas=['server-side-fallback-2026-07-01'], fallbacks='default',
            output_config={'effort': 'low', 'format': {'type': 'json_schema', 'schema': schema}},
            messages=[{'role': 'user', 'content': prompt}])
        if resp.stop_reason in ('refusal', 'schema_enforcement_failed', 'max_tokens'):
            log.warning('caption: Claude stop_reason=%s, using template', resp.stop_reason); return None
        text = next(b.text for b in resp.content if b.type == 'text')
        out = json.loads(text)
        if story['player']['name'].split()[-1].lower() not in out['hook'].lower():
            return None
        return out
    except Exception as e:  # any API problem -> template caption, never a crash
        log.warning('caption: Claude call failed (%s), using template', type(e).__name__)
        return None


def caption(story, photo, cfg):
    first, q, send = template_caption(story)
    body = plain_line(story) + f" Reported by {', '.join(source_names(story, 3))}."
    if cfg['caption'].get('use_claude'):
        c = claude_caption(story, cfg)
        if c:
            first, body, q, send = c['hook'], c['body'], c['question'], send_line(c['send_to_fans_of'])
    last = datetime.fromisoformat(story['latest']).astimezone(IST)
    src = f"Source: {', '.join(source_names(story, 3))} (latest report {last.day} {last:%b %Y})"
    credit = photo_credit(photo)
    parts = [first, '', body, '', q, send, '', src] + ([credit] if credit else []) + ['', cfg['caption']['follow_line'], '', ' '.join(hashtags(story))]
    return '\n'.join(parts)


def photo_credit(photo):
    if not photo:
        return ''
    c = f"Photo: {photo['artist']} / {photo['licence']} (cropped, text added), via {photo.get('source', 'Wikimedia Commons')}"
    if 'SA' in photo['licence'].upper().replace('-', ' ').split():
        c += '. This image is shared under the same licence.'
    return c


def plain_line(story):
    """Our own plain sentence from the facts (label, player, clubs), never a copied
    outlet headline, so it can't carry stale or odd wording."""
    p, st, dest, frm = story['player']['name'], story['status'], story['dest'], story['from_club']
    frm = frm if frm and frm != dest else None
    if story.get('renewal') and dest:
        return f'{p} has signed a new contract with {dest}.'
    if st == 'OFFICIAL':
        if dest and frm:
            return f"{p}'s move from {frm} to {dest} is confirmed."
        return f"{p}'s move to {dest} is confirmed." if dest else f"{p}'s transfer is confirmed."
    if st == 'DEAL NOT DONE':
        if dest and frm:
            return f'{dest} are in talks with {frm} over {p}. Nothing is signed yet.'
        return f'{dest} are in talks over {p}. Nothing is signed yet.' if dest else f'Talks over {p} are ongoing. Nothing is signed yet.'
    if st == 'FAKE':
        return f'Reports linking {p} with {dest} have been denied.' if dest else f'The latest {p} transfer report has been denied.'
    return f'{p} is being linked with {dest}. Not confirmed yet.' if dest else f'{p} is the subject of transfer talk. Not confirmed yet.'
