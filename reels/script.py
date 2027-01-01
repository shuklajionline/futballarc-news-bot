"""The spoken script for a news Reel (20-30 s).

Facts come ONLY from the record: its label, the player, the clubs in the
record/story key and the outlets' names. Nothing else is claimed (no fees,
dates, quotes or "sources close to")."""
import hashlib, re

WPS = 2.6                     # Kokoro at speed 1.0 speaks about 2.5-2.8 words a second
MIN_S, MAX_S = 20.0, 30.0
CTA = 'Follow for transfer news: REAL or FAKE.'
WINDOW_RE = re.compile(r'\b(january|winter)\s+(transfer\s+)?window\b|\btransfer window\b', re.I)

SHORT = {'Manchester United': 'Man United', 'Manchester City': 'Man City', 'Tottenham Hotspur': 'Spurs',
         'Paris Saint-Germain': 'PSG', 'Bayern Munich': 'Bayern', 'Atletico Madrid': 'Atletico',
         'Nottingham Forest': 'Forest', 'Borussia Dortmund': 'Dortmund', 'Wolverhampton Wanderers': 'Wolves'}
HEAD = {'Manchester United': 'MAN UTD', 'Manchester City': 'MAN CITY', 'Bayern Munich': 'BAYERN',
        'Atletico Madrid': 'ATLETICO', 'Nottingham Forest': 'FOREST', 'Tottenham': 'SPURS',
        'Tottenham Hotspur': 'SPURS', 'Paris Saint-Germain': 'PSG'}


# ---------------------------------------------------------------- facts from the record

def clubs(rec):
    """(destination, current club) from the record; the story key's 3rd part is the destination."""
    dest = rec.get('dest')
    if not dest:
        parts = (rec.get('key') or '').split('|')
        if len(parts) >= 3 and parts[-1] not in ('-', ''):
            dest = parts[-1]
    return dest or None, rec.get('from_club') or None


def outlet_name(o):
    o = o or ''
    if o.startswith('Fabrizio Romano'):
        return 'Fabrizio Romano'
    return re.sub(r'\s*\(via [^)]*\)$', '', o).strip()


def source_names(rec, n=2):
    src = sorted(rec.get('sources') or [], key=lambda s: (s.get('tier', 9), s.get('published') or ''))
    names = []
    for s in src:
        o = outlet_name(s.get('outlet'))
        if o and o not in names:
            names.append(o)
    return names[:n]


def is_window_general(rec):
    """True only for a story about the January transfer window as a whole (not one player)."""
    if rec.get('topic') in ('transfer_window', 'window'):
        return True
    player = (rec.get('player') or '').strip()
    if not player or WINDOW_RE.search(player):
        return True
    last = player.split()[-1].lower()
    titles = [s.get('title') or '' for s in rec.get('sources') or []]
    return bool(titles) and all(WINDOW_RE.search(t) and last not in t.lower() for t in titles)


def headline(rec):
    """Two on-screen lines: player name (yellow) and the action (white)."""
    label = rec.get('status_label', 'RUMOUR')
    dest, _ = clubs(rec)
    d = HEAD.get(dest, (dest or '').upper())
    action = {'OFFICIAL': f'JOINS {d}' if d else 'DEAL CONFIRMED',
              'DEAL NOT DONE': f'{d} TALKS ON' if d else 'TALKS ON',
              'FAKE': f'{d} MOVE DENIED' if d else 'MOVE DENIED',
              'RUMOUR': f'LINKED WITH {d}' if d else 'TRANSFER TALK'}.get(label, 'TRANSFER TALK')
    return (rec.get('player') or 'TRANSFER NEWS').upper(), action


# ---------------------------------------------------------------- the script

def _pick(options, seed):
    h = int(hashlib.sha1(seed.encode()).hexdigest(), 16)
    return options[h % len(options)]


def _who(names):
    if not names:
        return 'The reports', 'are'
    if len(names) == 1:
        return names[0], 'is'
    return f'{names[0]} and {names[1]}', 'are'


def build_script(rec):
    """Return {text, lines, hook, est_seconds, headline, source_line, window_general}.
    `lines` are sentences in order: hook, facts, verdict, question, follow line."""
    p = rec.get('player') or 'This one'
    last = p.split()[-1]
    label = rec.get('status_label', 'RUMOUR')
    dest, frm = clubs(rec)
    D = SHORT.get(dest, dest) if dest else None
    names = source_names(rec)
    who, are = _who(names)
    seed = rec.get('id') or p

    if label == 'OFFICIAL':
        hook = f"It's done. {p} is a {D} player." if D else f"It's official for {p}."
        facts = [f"{who} {are} reporting it as confirmed, so this one is not a rumour any more."]
        verdict = "Our call: official."
        q = _pick([f"Good signing for {D}, or too much money? Be honest." if D else "Good move for him? Be honest.",
                   f"Is {last} the player {D} were missing? Tell me below." if D else f"Where does {last} go from here? Tell me below."], seed)
    elif label == 'DEAL NOT DONE':
        hook = f"{p} to {D}? Close, but not done." if D else f"{p} talks are on, but it's not done."
        facts = [f"{who} {are} on this one." + (f" {D} are in talks for {last}, but nothing is signed yet." if D
                                                else f" Talks over {last} are going on, but nothing is signed yet.")]
        verdict = "So for now, it's deal not done."
        q = _pick(["Does it get over the line, or fall apart at the last minute? Tell me below.",
                   f"Would you be happy if {last} ends up at {D}? Yes or no." if D else "Gets done or falls apart? Tell me below."], seed)
    elif label == 'FAKE':
        hook = f"{p} to {D}? Don't believe it." if D else f"That {p} transfer story? Don't believe it."
        facts = [f"The move has been shot down, and {who} {are} reporting the denial."]
        verdict = "Our call: fake."
        q = _pick(["Did you fall for it? Be honest.", "How many of you shared this one already? Be honest."], seed)
    else:  # RUMOUR
        hook = f"{p} to {D}? Here's what's real." if D else f"{p} on the move? Here's what's real."
        facts = [f"{who} {are} reporting {D}'s interest in {p}." if D else f"{who} {are} linking {p} with a move.",
                 "Nothing is agreed and nothing is official."]
        verdict = "Right now it's a rumour, not a done deal."
        q = _pick([f"Would you want {last} at {D}? Yes or no." if D else "Real or fake? Drop your call below.",
                   f"Does {last} make {D} better? Tell me below." if D else "Would you take him at your club? Tell me below."], seed)

    lines = [hook, *facts, verdict, q, CTA]
    fillers = {'OFFICIAL': ["That's as solid as transfer news gets."],
               'FAKE': ["If it pops up on your feed, don't share it."],
               'DEAL NOT DONE': ["We'll keep checking this one."],
               'RUMOUR': ["We'll keep checking this one."]}.get(label, [])[:]
    while est_seconds(lines) < MIN_S and fillers:
        lines.insert(-2, fillers.pop(0))
    if est_seconds(lines) > MAX_S:
        lines.remove(verdict)
    text = ' '.join(lines)
    src_line = f"Source: {', '.join(names)}" if names else ''
    return {'text': text, 'lines': lines, 'hook': hook, 'est_seconds': round(est_seconds(lines), 1),
            'headline': headline(rec), 'source_line': src_line, 'window_general': is_window_general(rec)}


def est_seconds(lines):
    words = sum(len(l.split()) for l in lines)
    pauses = 0.25 * len(lines)
    return words / WPS + pauses


def reel_caption(rec, cfg):
    """The picture post's caption (facts, source, credit, follow line, 5 hashtags)
    plus the YouTube line ONLY for a story about the January window in general."""
    cap = rec.get('caption') or ''
    follow = (cfg.get('caption') or {}).get('follow_line', 'Follow @futballarc for transfer news you can actually trust.')
    if follow not in cap:
        cap = cap.rstrip() + '\n\n' + follow
    if is_window_general(rec):
        yt = 'Full video on YouTube: youtu.be/KnlzDm3eXCc'
        cap = cap.replace(follow, f'{yt}\n\n{follow}', 1)
    return cap
