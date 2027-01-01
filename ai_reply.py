"""Smart, data-backed replies to factual comments, with a FREE model on the GitHub runner.

No paid API. The main bot run flags comments that state or question a fact
("needs a fact check"). This script (comments-ai workflow) then:
  1. re-reads each flagged comment and its post caption from the Instagram Graph API,
  2. fetches the data BY CODE: official FPL stats, recent news headlines (Google News RSS),
     the post's own caption/sources,
  3. asks a small local model (Qwen3-4B, Apache-2.0, via llama.cpp on CPU) to judge the
     comment (right / wrong / partly / opinion) and phrase a short witty reply using ONLY
     the numbered facts it is given,
  4. guard: every number in the reply must be in the fetched facts (or the comment itself);
     otherwise nothing is posted and the comment stays flagged for the owner.
Results go to state/ai_replies.json (its own file, so it never clashes with the bot's commits).

  python ai_reply.py                 answer pending flagged comments (max 6 per run)
  python ai_reply.py --dry-run       build replies and print them, post nothing
  python ai_reply.py --force ID      also (re)consider one comment id (owner-approved follow-up)
"""
import argparse, json, os, re, subprocess, sys, time
import xml.etree.ElementTree as ET
from urllib.parse import quote

import common
import factcheck

log = common.get_logger()
AI_F = common.STATE / 'ai_replies.json'
COMMENTS_F = common.STATE / 'comments.json'
PER_RUN = 6
SERVER = 'http://127.0.0.1:8080'
VERDICTS = ('right', 'wrong', 'partly', 'opinion')
STOP = {'The', 'This', 'That', 'What', 'When', 'Why', 'How', 'Who', 'And', 'But', 'For', 'With', 'Not', 'Yes', 'No',
        'Lol', 'Bro', 'Madrid', 'United', 'City'}

# ------------------------------------------------------------------ evidence (code only)


def _gn(query, n=5):
    url = 'https://news.google.com/rss/search?q=' + quote(f'{query} when:30d') + '&hl=en-GB&gl=GB&ceid=GB:en'
    try:
        root = ET.fromstring(common.http_get(url, timeout=20).content)
    except Exception as e:
        log.warning('ai_reply: news search failed (%s)', type(e).__name__)
        return []
    out = []
    for it in list(root.iter('item'))[:n]:
        src = it.find('source')
        outlet = (src.text or '').strip() if src is not None else ''
        title = re.sub(r'\s+-\s+[^-]+$', '', it.findtext('title') or '').strip()
        date = (it.findtext('pubDate') or '')[5:16]
        if title:
            out.append(f'{title} ({outlet}, {date})')
    return out


def names_in(text):
    """Proper names a comment talks about (e.g. 'Maguire', 'Como', 'Jacobo Ramon')."""
    found = re.findall(r"\b([A-Z][a-zà-ÿ'\-]+(?:\s+[A-Z][a-zà-ÿ'\-]+)?)\b", text or '')
    return [f for f in dict.fromkeys(found) if f.split()[0] not in STOP and len(f) > 2][:4]


def gather_evidence(comment, caption, post_player=None, stats=None, news=None):
    """Facts, each with its source. Nothing here comes from a model."""
    facts = []
    if stats is None:
        stats = factcheck.fpl_stats([comment, caption, post_player or ''])
    for s in stats:
        facts.append(f"{s['player']} ({s['club']}): {s['pl_minutes']} Premier League minutes, {s['pl_starts']} starts, "
                     f"{s['pl_goals']} goals, {s['pl_assists']} assists this season [{s['source']}]")
    for line in (caption or '').splitlines():
        if re.match(r'\s*(source|reported|photo)', line, re.I) or re.search(r'\d', line):
            facts.append(f'Our post says: {line.strip()} [post caption]')
    if news is None:
        news = []
        full = [s_['player'] for s_ in (stats or [])] + ([post_player] if post_player else [])
        queries = full + [n for n in names_in(comment) if ' ' in n or len(n) >= 6]
        for q in list(dict.fromkeys(queries))[:3]:
            key = q.split()[-1].lower()
            news += [f'{h} [news headline]' for h in _gn(q) if key in h.lower()]
    facts += news
    return [f for f in dict.fromkeys(facts) if f][:16]


# ------------------------------------------------------------------ verdicts decided by code

PLAYING_RE = re.compile(r"\b(is|are|he'?s|hes)\s+(getting|playing|get)\s+(minutes|mins|games|game time|chances)|"
                        r"\bplays?\s+(every|all|loads|a lot|regularly)|\bgetting\s+(minutes|mins|games)|\bhas been playing", re.I)
NOT_PLAYING_RE = re.compile(r"\b(never|doesn'?t|does not|isn'?t|is not|not)\s+(play|playing|get|getting|start|starting)\b|"
                            r"\bno (minutes|mins|game ?time)\b|\bbench(ed|warmer)?\b|\bnot getting (minutes|games)", re.I)
STARTS_RE = re.compile(r"\bstarts?\s+(every|all|each)\b|\bstarting every\b|\bregular starter\b|\bstarted every", re.I)


def stat_verdict(comment, stats):
    """Decide right/wrong for common playing-time claims from the official numbers.
    Returns (verdict, hint) or None when code can't decide."""
    if not stats:
        return None
    s = stats[0]
    mins, starts = s.get('pl_minutes') or 0, s.get('pl_starts') or 0
    c = comment or ''
    if STARTS_RE.search(c):
        return ('wrong', f"{s['player']} has only {starts} Premier League starts") if starts < 10 else None
    if NOT_PLAYING_RE.search(c) and not PLAYING_RE.search(c):
        if mins >= 200:
            return 'wrong', f"{s['player']} has {mins} Premier League minutes ({starts} starts)"
        return None
    if PLAYING_RE.search(c):
        if mins >= 200:
            return 'right', f"{s['player']} has {mins} Premier League minutes, but only {starts} starts"
        if mins < 90:
            return 'wrong', f"{s['player']} has only {mins} Premier League minutes"
    return None


# ------------------------------------------------------------------ local model

PROMPT = """/no_think
You reply to Instagram comments for The Football Arc, a football transfer news page.
Comment: "{comment}"

Facts you may use. Use ONLY these facts and numbers. Never add a number that is not written here. Never mention the word "fact":
{facts}
{decided}
{example}

Task:
1. Decide the verdict (if it is decided above, use that one): "right" (the commenter is correct), "wrong" (they are not), "partly" (some of it is right), "opinion" (mainly an opinion with facts inside), or "unknown" (the facts above don't cover it).
2. Write ONE reply, max 2 short sentences, under 240 characters, in the comment's language. Light football banter, one emoji is fine. Joke about the situation or the club, never about the commenter. If right, admit it with the number. If wrong, correct kindly with the number. If partly, say which part. If opinion, react to each fact with the numbers and end with a short question. Say "reports say" for things a club hasn't confirmed. No links, hashtags or @mentions. If unknown, leave reply empty.
Answer with JSON only: {{"verdict": "...", "reply": "..."}}"""


EXAMPLES = {
    'right': 'comment "Saka IS playing loads, what are you on about" -> {"verdict": "right", "reply": "Fair shout 😅 '
             '1,200 PL minutes says you\'re spot on, even if plenty came off the bench."}',
    'wrong': 'comment "Saka isn\'t even playing" -> {"verdict": "wrong", "reply": "He\'s on 1,200 PL minutes this season, '
             'so he\'s definitely playing 😅 Arsenal fans would riot otherwise."}',
    None: 'comment "Arsenal should sell Saka and buy two wingers" -> {"verdict": "opinion", "reply": "Bold 😂 Reports say '
          'his deal runs to 2027, so any sale would cost a fortune. Who are the two wingers?"}',
}


class LocalLLM:
    """llama.cpp server with Qwen3-4B on the runner's CPU (started on first use)."""

    def __init__(self, binary=None, model=None):
        self.binary = binary or os.environ.get('LLAMA_SERVER', 'llm/llama-server')
        self.model = model or os.environ.get('LLM_MODEL', 'llm/Qwen3-4B-Q4_K_M.gguf')
        self.proc, self.stats = None, {'calls': 0, 'seconds': 0.0, 'load_seconds': 0.0}

    def start(self):
        if self.proc:
            return True
        if not (os.path.exists(self.binary) and os.path.exists(self.model)):
            log.warning('ai_reply: local model not installed (%s)', self.model)
            return False
        t = time.time()
        self.proc = subprocess.Popen([self.binary, '-m', self.model, '-c', '4096', '-t', str(os.cpu_count() or 4),
                                      '--port', '8080', '--host', '127.0.0.1'],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(240):
            try:
                if common.SESSION.get(SERVER + '/health', timeout=2).status_code == 200:
                    self.stats['load_seconds'] = round(time.time() - t, 1)
                    return True
            except Exception:
                pass
            time.sleep(1)
        self.stop()
        return False

    def __call__(self, prompt):
        if not self.start():
            return None
        t = time.time()
        try:
            r = common.SESSION.post(SERVER + '/v1/chat/completions', timeout=180, json={
                'messages': [{'role': 'user', 'content': prompt}], 'temperature': 0.4, 'max_tokens': 200,
                'response_format': {'type': 'json_object'}})
            r.raise_for_status()
            text = r.json()['choices'][0]['message']['content']
        except Exception as e:
            log.warning('ai_reply: model call failed (%s)', type(e).__name__)
            return None
        finally:
            self.stats['calls'] += 1
            self.stats['seconds'] += time.time() - t
        return text

    def stop(self):
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except Exception:
                self.proc.kill()
            self.proc = None


def _ask(comment, facts, llm, decided=None):
    hint = ''
    if decided:
        hint = (f'\nThe verdict is already decided from official numbers: "{decided[0]}". '
                f'Key point: {decided[1]}. Write the reply for that verdict.\n')
    ex = EXAMPLES.get(decided[0] if decided else None, EXAMPLES[None])
    prompt = PROMPT.format(comment=comment.replace('"', "'")[:400], facts='\n'.join(f'- {f}' for f in facts),
                           decided=hint, example='Example of the style (a different player): ' + ex)
    return llm(prompt)


def judge(comment, facts, llm, stats=None):
    """Returns {verdict, reply} only if it passes every guard, else None.
    Stat claims get their verdict from code; otherwise two model answers must agree."""
    if not facts:
        return None
    decided = stat_verdict(comment, stats)
    out = _parse(_ask(comment, facts, llm, decided))
    if not out:
        return None
    if decided:
        if out['verdict'] != decided[0]:
            out['verdict'] = decided[0]      # code wins; the wording must still pass the guards
        low = out['reply'].lower()
        if decided[0] == 'right' and re.search(r"\b(you'?re|you are) wrong\b|\bnot true\b|\bincorrect\b|\bnope\b|"
                                               r"meant someone else|maybe you meant|not quite", low):
            return None                      # wording contradicts the verdict
        if decided[0] == 'wrong' and re.search(r"\b(you'?re|you are) right\b|\bfair (shout|point)\b|\bspot on\b", low):
            return None
    else:
        second = _parse(_ask(comment, facts, llm))
        if not second or second['verdict'] != out['verdict']:
            log.info('ai_reply: model unsure (two different verdicts), not posting')
            return None
    return _guard(out, comment, facts)


def _parse(raw):
    if not raw:
        return None
    raw = re.sub(r'<think>.*?</think>', '', raw, flags=re.S).strip()
    m = re.search(r'\{.*\}', raw, re.S)
    try:
        out = json.loads(m.group(0)) if m else None
    except ValueError:
        out = None
    if not isinstance(out, dict) or out.get('verdict') not in VERDICTS:
        return None
    return {'verdict': out['verdict'], 'reply': re.sub(r'\s+', ' ', out.get('reply') or '').strip()}


def _guard(out, comment, facts):
    reply = out['reply']
    if not reply or len(reply) > 280 or re.search(r'https?://|www\.|#\w|@\w|\bfacts?\b|our post (said|says)', reply, re.I):
        return None
    if reply.rstrip().endswith(('...', '\u2026')):
        return None   # trailing off mid-thought
    evidence = '\n'.join(facts)
    if not factcheck.numbers_backed(reply, evidence, comment):
        log.info('ai_reply: reply dropped, it had a number not in the data')
        return None
    if out['verdict'] in ('right', 'wrong', 'partly') and not (factcheck.numbers(reply) & factcheck.numbers(evidence)):
        return None  # a verdict on a fact must quote at least one fetched number
    return {'verdict': out['verdict'], 'reply': reply}


# ------------------------------------------------------------------ Instagram

class IG:
    def __init__(self, cfg):
        import publish
        self.p, self.base = publish, publish._base(cfg)
        self.tok, self.uid = publish._creds()

    def _get(self, path, fields):
        return self.p._check(common.SESSION.get(f'{self.base}/{path}', params={'fields': fields, 'access_token': self.tok}, timeout=30))

    def comment(self, cid):
        return self._get(cid, 'id,text,timestamp')

    def caption(self, media_id):
        return self._get(media_id, 'caption').get('caption') or ''

    def reply(self, cid, message):
        r = common.SESSION.post(f'{self.base}/{cid}/replies', data={'message': message, 'access_token': self.tok}, timeout=30)
        return self.p._check(r).get('id')


def pending(comments_state, ai_state, force=()):
    out = []
    for r in comments_state.get('comments', []):
        cid = r.get('comment_id')
        if cid in ai_state:
            continue
        if cid in force or (r.get('flagged') and r.get('flag_reason') == 'needs a fact check' and not r.get('reply')):
            out.append(r)
    return out


def run(cfg, dry=False, force=(), ig=None, llm=None, evidence_fn=gather_evidence, bot_posts=None, stats_fn=None):
    ai = common.read_json(AI_F, {})
    todo = pending(common.read_json(COMMENTS_F, {}), ai, force)[:PER_RUN]
    summary = {'pending': len(todo), 'replied': 0, 'no_data': 0, 'dropped': 0, 'errors': 0, 'replies': []}
    if not todo or common.kill_switch():
        return summary
    ig = ig or IG(cfg)
    llm = llm or LocalLLM()
    posts = {p.get('media_id'): p for p in (bot_posts if bot_posts is not None else common.read_json(common.STATE / 'posts.json', []))}
    try:
        for r in todo:
            cid, mid = r['comment_id'], r.get('media_id')
            try:
                text = ig.comment(cid).get('text') or ''
                caption = ig.caption(mid) if mid else ''
            except Exception as e:
                summary['errors'] += 1; log.warning('ai_reply: could not read comment (%s)', type(e).__name__); continue
            bp = posts.get(mid) or {}
            stats = factcheck.fpl_stats([text, caption, bp.get('player') or '']) if stats_fn is None else stats_fn(text, caption)
            facts = evidence_fn(text, caption, bp.get('player'), stats=stats)
            res = judge(text, facts, llm, stats=stats)
            entry = {'platform': 'instagram', 'media_id': mid, 'at': common.now().isoformat(),
                     'facts_used': [re.sub(r'@\w+', '', f)[:160] for f in facts[:8]]}
            if not res:
                entry['result'] = 'no reply: no usable data, or the model broke a rule'
                if dry:
                    summary['replies'].append({'verdict': None, 'reply': None, 'facts': facts[:8]})
                summary['no_data' if not facts else 'dropped'] += 1
            elif dry:
                entry.update(result='dry run', verdict=res['verdict'], reply=res['reply'])
                summary['replies'].append({**res, 'facts': facts[:8]})
            else:
                try:
                    ig.reply(cid, res['reply'])
                    entry.update(result='replied', verdict=res['verdict'], reply=res['reply'])
                    summary['replied'] += 1; summary['replies'].append(res)
                except Exception as e:
                    entry['result'] = f'reply failed: {type(e).__name__}'; summary['errors'] += 1
            ai[cid] = entry
            common.log_event('ai_comment', comment_id=cid, media_id=mid, result=entry['result'],
                             verdict=entry.get('verdict'), reply=entry.get('reply'))
            if not dry:
                common.write_json(AI_F, ai)
    finally:
        if hasattr(llm, 'stop'):
            llm.stop()
    summary['llm'] = getattr(llm, 'stats', None)
    return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--force', default='')
    a = ap.parse_args()
    s = run(common.load_config(), dry=a.dry_run, force=tuple(x for x in a.force.split(',') if x))
    text = json.dumps(s, indent=2, ensure_ascii=False)
    print(text)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as f:
            f.write('### AI comment replies (Qwen3-4B on the runner)\n```\n' + text + '\n```\n')


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        log.exception('ai_reply crashed: %s', e)
        sys.exit(1)
