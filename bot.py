"""The Football Arc news bot: a standalone program (no Claude session needed).

  python bot.py run --dry-run   collect, rank, build 3 posts in out/, post nothing
  python bot.py run             one cycle (GitHub Actions runs this every 30 min)
  python bot.py status          show the queue
  python bot.py summary         write today's summary (state/daily/)
  python bot.py check-instagram test the Graph API token (reads only)
  python bot.py review / approve ID / reject ID   only used in "approve" mode
"""
import argparse, json, re, sys, time
from datetime import datetime, timedelta
from pathlib import Path

import approve, checks, collect, compose, publish, rank, render, tokens, wiki
from common import (BOT, DAILY, IST, LOG_JSONL, MEDIA, OUT, STATE, fix_mojibake, get_logger, kill_switch, load_config,
                    load_control, log_event, now, read_json, write_json)

log = get_logger()
HISTORY_F = STATE / 'history.json'
POSTS_F = STATE / 'posts.json'


def slug(s):
    return re.sub(r'[^a-z0-9]+', '_', s.lower()).strip('_')[:40]


def learning(cfg):
    return datetime.now(IST).strftime('%Y-%m-%d') <= cfg.get('learning_until', '')


# ---------------------------------------------------------------- post building

def make_post(story, folder, cfg):
    """Licensed photo -> image -> caption. No licensed photo -> text-only card."""
    ok, rejected = wiki.photo_candidates(story['player'])
    folder.mkdir(parents=True, exist_ok=True)
    lines, sub = compose.headline(story)
    im, ph = None, None
    for cand in ok[:4]:
        try:
            im, ph = render.download(cand['url']), cand
            break
        except Exception as e:
            log.warning('photo download failed %s: %s', cand['title'], e)
    if ph is None:
        log.info('no licensed photo for %s (%d rejected) - text-only card', story['player']['name'], len(rejected))
    credit = f"Photo: {ph['artist']} / {ph['licence']}" if ph else ''
    img = render.make(folder / 'post.jpg', im, story['status'], lines, sub, credit)
    cap = compose.caption(story, ph, cfg)
    (folder / 'caption.txt').write_text(cap, encoding='utf-8')
    write_json(folder / 'story.json', {'story': story, 'photo': ph, 'photos_rejected': rejected[:10],
                                       'headline': [l for l, _ in lines], 'sub': sub})
    return {'image': str(img), 'caption': cap, 'photo': ph}


def report(folder, stories, made, reasons):
    rows = ['| # | score | player | label | check | outlets | from -> to | result |', '|---|---|---|---|---|---|---|---|']
    for i, s in enumerate(stories[:30], 1):
        rows.append(f"| {i} | {s['score']} | {s['player']['name']} | {s['status']} | {'pass' if s['verified'] else 'FAIL'} | "
                    f"{len(s['sources'])} | {s['from_club'] or '?'} -> {s['dest'] or '?'} | "
                    f"{'POST' if s['id'] in made else reasons.get(s['id'], '')} |")
    (folder / 'ranking.md').write_text(f"# Ranking {datetime.now(IST):%d %b %Y %H:%M} IST\n\n" + '\n'.join(rows) + '\n', encoding='utf-8')


# ---------------------------------------------------------------- one run

def apply_control(stories, ctrl):
    bl, bo = ctrl.get('block', {}), ctrl.get('boost', {})
    low = lambda xs: {x.lower() for x in xs or []}
    bp, bc, bw = low(bl.get('players')), low(bl.get('clubs')), low(bl.get('words'))
    up, uc = low(bo.get('players')), low(bo.get('clubs'))
    for s in stories:
        clubs = {c.lower() for c in [s['dest'], s['from_club']] if c}
        text = ' '.join(x['title'] for x in s['sources']).lower()
        if s['player']['name'].lower() in bp or clubs & bc or any(w in text for w in bw):
            s['blocked'] = True
        if s['player']['name'].lower() in up or clubs & uc:
            s['score'] = round(s['score'] + 15, 1); s['boosted'] = True
    stories.sort(key=lambda s: s['score'], reverse=True)


def cmd_run(cfg, dry):
    t0 = now()
    ctrl = load_control()
    auto = ctrl.get('mode', 'auto') == 'auto'
    min_score = ctrl.get('min_score', cfg.get('min_score', 45))
    queue, history = approve.load_queue(), read_json(HISTORY_F, {})
    posted_keys = set(history.get('_posted_keys', []))
    if not dry and not auto:
        approve.poll_telegram(cfg)
        queue = approve.load_queue()

    items = collect.collect(cfg)
    rank.resolve_players(items)
    stories = rank.build_stories(items, cfg, history)
    apply_control(stories, ctrl)
    states = checks.progress(stories, dry)

    queued_keys = {v.get('key') for v in queue.values()}
    waiting = sum(1 for v in queue.values() if v['status'] in ('pending', 'ready', 'approved'))
    limit = cfg['posts_per_run'] if dry else max(0, min(cfg['posts_per_run'], cfg.get('max_pending', 6) - waiting))
    run_id = datetime.now(IST).strftime('%Y%m%d-%H%M')
    run_dir = OUT / (run_id + ('-dryrun' if dry else ''))
    run_dir.mkdir(parents=True, exist_ok=True)
    made, reasons = {}, {}

    for s in stories:
        k = checks.key(s)
        n_rel = sum(1 for x in s['sources'] if x['tier'] == 1)
        reason = None
        if s['status'] in checks.STRICT and states.get(k) == 'failed':
            if n_rel >= cfg['min_reliable_outlets']:
                s['status'] = 'RUMOUR'; s['check_reason'] += '; failed the three-check rule, posted as RUMOUR'
                k = checks.key(s)
            else:
                reason = 'failed the three-check rule'
        if reason:
            pass
        elif not s['verified']:
            reason = f'weak sources ({n_rel} reliable outlet)'
        elif s.get('blocked'):
            reason = 'blocked in control.json'
        elif k in posted_keys:
            reason = 'duplicate (already posted)'
        elif k in queued_keys:
            reason = 'already in queue'
        elif not s['cooldown_ok']:
            reason = 'player posted in the last 72h'
        elif not dry and s['score'] < min_score:
            reason = f'score below {min_score}'
        elif not dry and s['status'] in checks.STRICT and states.get(k) != 'passed':
            reason = 'waiting for fact check 2 (30 min later)'
        elif len(made) >= limit:
            reason = 'run limit reached'
        if reason is None:
            try:
                post = make_post(s, run_dir / f"{len(made) + 1:02d}_{slug(s['player']['name'])}", cfg)
                made[s['id']] = (s, post, k)
            except Exception as e:  # one bad story never stops the run
                reason = f'could not build post: {type(e).__name__}'
                log.warning('%s: %s', s['player']['name'], e)
        reasons[s['id']] = reason or 'queued'
        ev = dict(story_id=s['id'], key=k, player=s['player']['name'], label=s['status'], score=s['score'],
                  verified=s['verified'], outcome='made' if reason is None else 'skipped', reason=reason,
                  check=s['check_reason'], dry_run=dry)
        if learning(cfg):
            ev.update(score_parts=s['score_parts'], sources=[f"{x['outlet']}: {x['title']}" for x in s['sources']],
                      photo=None)
        log_event('story', **ev)
    report(run_dir, stories, made, reasons)
    wiki.save_cache()

    if dry:
        log.info('DRY RUN: %d posts in %s - nothing queued or published', len(made), run_dir)
        return

    for sid, (s, post, k) in made.items():
        qid = f"{run_id}-{slug(s['player']['name'])[:20]}"
        keep = MEDIA / 'posts' / f'{qid}.jpg'  # committed to the repo, so later runs (and Instagram) can use it
        keep.parent.mkdir(parents=True, exist_ok=True)
        keep.write_bytes(Path(post['image']).read_bytes())
        post['image'] = keep.relative_to(BOT).as_posix()
        item = {'id': qid, 'story_id': sid, 'key': k, 'check_key': k, 'status': 'ready' if auto else 'pending',
                'status_label': s['status'], 'score': s['score'], 'check': s['check_reason'],
                'image': post['image'], 'caption': post['caption'], 'player': s['player']['name'],
                'photo': post['photo'], 'sources': s['sources'], 'story_latest': s['latest'], 'created': now().isoformat()}
        queue[qid] = item
        history[s['player']['name'].lower()] = now().isoformat()
        if not auto:
            try:
                approve.send_for_approval(item, cfg)
            except Exception as e:
                log.warning('could not send %s for approval: %s', qid, type(e).__name__)
    approve.save_queue(queue)
    write_json(HISTORY_F, history)
    publish_due(cfg, ctrl)
    if cfg['instagram'].get('enabled'):
        import comments  # phase 4: replies to comments on our own posts; never raises
        summary = comments.run(cfg, load_control())
        if summary.get('flagged'):
            approve.notify(f"{summary['flagged']} comment(s) flagged for you (hate/abuse or a re-check request). See the panel's Comments tab.", cfg)
    import yt_comments  # phase 5: replies on our YouTube videos; off unless control.json youtube_comments.enabled
    yt = yt_comments.run(cfg, load_control())
    if yt.get('flagged'):
        approve.notify(f"{yt['flagged']} YouTube comment(s) flagged for you. See the panel's Comments tab > YouTube.", cfg)
    try:
        tokens.maintain(cfg)
    except Exception as e:
        log.warning('token maintenance failed: %s', e)
    write_summary(cfg)
    prune()
    log.info('run done in %ds', (now() - t0).total_seconds())


# ---------------------------------------------------------------- publishing

def due_slot(cfg, ctrl):
    sc = cfg['schedule']
    t = now()
    posts = read_json(POSTS_F, [])
    taken = [datetime.fromisoformat(p['published_at']) for p in posts] + \
            [datetime.strptime(x, '%Y-%m-%d %H:%M').replace(tzinfo=IST) for x in sc.get('external_posts_ist', [])]
    grace = timedelta(minutes=sc['publish_grace_minutes'])
    win = ctrl.get('window_ist', {'start': '17:00', 'end': '01:00'})
    ws, we = [tuple(map(int, win[k].split(':'))) for k in ('start', 'end')]
    per_day = int(ctrl.get('posts_per_day', sc['max_posts_per_day']))
    for hm in sc['slots_ist']:
        h, m = map(int, hm.split(':'))
        for back in (0, 1):
            d = (t.astimezone(IST) - timedelta(days=back)).date()
            st = datetime(d.year, d.month, d.day, h, m, tzinfo=IST)
            if not (st <= t <= st + grace):
                continue
            mins = h * 60 + m
            in_win = (mins >= ws[0] * 60 + ws[1]) or (mins <= we[0] * 60 + we[1] and we < ws)
            if not in_win:
                return None, f'{hm} is outside the posting window'
            if sum(1 for x in taken if publish.evening_of(x) == publish.evening_of(st)) >= per_day:
                return None, f'daily limit {per_day} reached'
            if any(abs(x - st) < timedelta(hours=sc['min_gap_hours']) for x in taken):
                return None, 'less than 2 hours since the last post'
            return st, 'ok'
    return None, 'no slot now'


def publish_due(cfg, ctrl):
    ks = kill_switch()
    if ks:
        log.info('kill switch on (%s): not posting', ks); log_event('paused', reason=ks); return
    queue = approve.load_queue()
    t = now()
    max_age = timedelta(hours=cfg['max_story_age_hours'] + 12)
    for v in queue.values():  # expire stale news
        if v['status'] in ('ready', 'approved', 'pending') and t - datetime.fromisoformat(v['story_latest']) > max_age:
            v['status'] = 'expired'; log_event('expired', id=v['id'], player=v['player'])
    approve.save_queue(queue)
    slot, why = due_slot(cfg, ctrl)
    if not slot:
        if why != 'no slot now':
            log_event('slot_skipped', reason=why)
        return
    history = read_json(HISTORY_F, {})
    posted_keys = set(history.get('_posted_keys', []))
    min_score = ctrl.get('min_score', cfg.get('min_score', 45))
    cands = [v for v in queue.values() if v['status'] in ('ready', 'approved') and v['id'] not in ctrl.get('skip_ids', [])
             and v['score'] >= min_score]
    for v in queue.values():
        if v['id'] in ctrl.get('skip_ids', []) and v['status'] in ('ready', 'approved', 'pending'):
            v['status'] = 'skipped'; log_event('skipped_by_control', id=v['id'], player=v['player'])
    cands.sort(key=lambda v: (v['id'] != ctrl.get('post_next'), -v['score']))
    for v in cands:
        if v['key'] in posted_keys:
            v['status'] = 'skipped'; log_event('story', key=v['key'], player=v['player'], outcome='skipped', reason='duplicate'); continue
        cap = fix_mojibake(v['caption'])
        if cap is None:
            v['status'] = 'skipped'
            log_event('story', key=v['key'], player=v['player'], outcome='skipped', reason='caption has broken characters')
            continue
        v['caption'] = cap
        ok, detail = checks.check3(v)
        if not ok:
            v['status'] = 'skipped'
            log_event('story', key=v['key'], player=v['player'], label=v['status_label'], outcome='skipped',
                      reason=f'fact check 3: {detail}')
            continue
        if not cfg['instagram']['enabled']:
            log.info('slot %s: would post %s, but instagram.enabled is false', slot.strftime('%H:%M'), v['player'])
            log_event('would_publish', id=v['id'], player=v['player'], slot=slot.isoformat())
            approve.save_queue(queue); return
        try:
            if v.get('type') == 'reel':
                if not cfg.get('reels', {}).get('enabled'):
                    continue
                from reels.publish_reel import publish_reel
                mid, link, url = publish_reel(BOT / v['video'], v['caption'], BOT / v['cover'], cfg)
            else:
                mid, link, url = publish.publish(BOT / v['image'], v['caption'], cfg)
        except Exception as e:
            v['status'] = 'failed'; v['error'] = str(e)[:300]
            log.error('publish %s failed: %s', v['id'], e)
            log_event('publish_failed', id=v['id'], player=v['player'], error=str(e)[:300])
            approve.notify(f"Could not post {v['player']}: {str(e)[:200]}", cfg)
            continue
        v.update(status='published', published_at=now().isoformat(), media_id=mid, permalink=link, image_url=url)
        if v.get('type') == 'reel':
            reels_f = STATE / 'reels.json'
            rj = read_json(reels_f, {})
            if v['id'] in rj:
                rj[v['id']].update(status='published', permalink=link, published_at=v['published_at'])
                write_json(reels_f, rj)
        checks.mark_posted(v['check_key'])
        posts = read_json(POSTS_F, [])
        posts.append({k: v.get(k) for k in ('id', 'type', 'key', 'player', 'status_label', 'score', 'check', 'caption', 'sources',
                                            'photo', 'image_url', 'media_id', 'permalink', 'published_at')} | {'slot': slot.isoformat()})
        write_json(POSTS_F, posts)
        history.setdefault('_posted_keys', []).append(v['key'])
        write_json(HISTORY_F, history)
        log_event('published', id=v['id'], player=v['player'], label=v['status_label'], permalink=link, slot=slot.isoformat())
        approve.notify(f"Posted {v['player']} ({v['status_label']}) {link}", cfg)
        approve.save_queue(queue)
        return
    approve.save_queue(queue)
    log_event('slot_skipped', slot=slot.isoformat(), reason='no story strong enough')
    log.info('slot %s skipped: no story strong enough', slot.strftime('%H:%M'))


# ---------------------------------------------------------------- summary + cleanup

def write_summary(cfg, day=None):
    day = day or publish.evening_of(now())
    DAILY.mkdir(exist_ok=True)
    evs = []
    if LOG_JSONL.exists():
        for line in LOG_JSONL.read_text(encoding='utf-8').splitlines():
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if publish.evening_of(datetime.fromisoformat(e['at'])) == day and not e.get('dry_run'):
                evs.append(e)
    pub = [e for e in evs if e['kind'] == 'published']
    skipped = {}
    for e in evs:
        if e['kind'] == 'story' and e.get('outcome') == 'skipped':
            skipped[e['player']] = e.get('reason')
    lines = [f'# Daily summary {day}', '', f'Posts published: {len(pub)}']
    lines += [f"- {e['player']} ({e['label']}) {e.get('permalink') or ''}" for e in pub]
    lines += ['', f"Slots skipped: {sum(1 for e in evs if e['kind'] == 'slot_skipped')}",
              f"Fact checks run: {sum(1 for e in evs if e['kind'] == 'fact_check')} "
              f"(failed: {sum(1 for e in evs if e['kind'] == 'fact_check' and not e.get('ok'))})",
              f"Errors: {sum(1 for e in evs if e['kind'] == 'publish_failed')}", '', f'Stories skipped: {len(skipped)}']
    lines += [f'- {p}: {r}' for p, r in list(skipped.items())[:40]]
    (DAILY / f'{day}.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    sent = read_json(DAILY / 'sent.json', {})
    h = datetime.now(IST).hour
    if 2 <= h < 12 and str(day) not in sent and str(day) < str(datetime.now(IST).date()):
        approve.notify('\n'.join(lines)[:3500], cfg)
        sent[str(day)] = True; write_json(DAILY / 'sent.json', sent)


def prune(days=60):
    cut = time.time() - days * 86400
    for d in (MEDIA, OUT):
        if d.exists():
            for f in d.rglob('*'):
                if f.is_file() and f.stat().st_mtime < cut:
                    f.unlink()
    if LOG_JSONL.exists():
        keep = [l for l in LOG_JSONL.read_text(encoding='utf-8').splitlines()
                if l and json.loads(l)['at'] >= (now() - timedelta(days=days)).isoformat()]
        LOG_JSONL.write_text('\n'.join(keep) + ('\n' if keep else ''), encoding='utf-8')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['run', 'review', 'approve', 'reject', 'status', 'summary', 'check-instagram'])
    ap.add_argument('id', nargs='?')
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args()
    cfg = load_config()
    if a.cmd == 'run':
        cmd_run(cfg, a.dry_run)
    elif a.cmd == 'review':
        approve.serve(cfg)
    elif a.cmd in ('approve', 'reject'):
        ok = approve.set_status(a.id, 'approved' if a.cmd == 'approve' else 'rejected', 'command line')
        print('done' if ok else 'not found or already decided')
    elif a.cmd == 'status':
        for k, v in approve.load_queue().items():
            print(f"{k:34} {v['status']:9} {v['status_label']:13} {v['score']:6} {v['player']}")
    elif a.cmd == 'summary':
        write_summary(cfg); print('written to', DAILY)
    elif a.cmd == 'check-instagram':
        info, lim = publish.check_account(cfg)
        print('connected as @' + info.get('username', '?'), '| publishing limit:', json.dumps(lim.get('data')))


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(1)
    except Exception as e:  # never leave a half-written run: log it, next run starts clean
        get_logger().exception('run crashed: %s', e)
        log_event('crash', error=f'{type(e).__name__}: {str(e)[:300]}')
        sys.exit(1)
