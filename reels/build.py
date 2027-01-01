"""Build today's news Reel and put it in the queue (publishing is done by bot.py).

  python -m reels.build                 build + queue (GitHub Actions, reel.yml)
  python -m reels.build --dry-run       build into out/reels/ only, no state written
  python -m reels.build --placeholder-voice --dry-run   local test without Kokoro (silent audio)
  python -m reels.build --id QUEUE_ID   use this story instead of the best one

Candidate = a story the bot already built and fact-checked (state/queue.json items
that are ready/approved/published, and state/posts.json records), fresh, not
reeled before (state/reels.json). FAKE and OFFICIAL need their state/checks.json
record to be "passed" or "posted". At most `reels_per_day` (config, default 1)
per IST day."""
import argparse, json, re, sys
from datetime import datetime, timedelta
from pathlib import Path

from . import script as rscript
from . import voice as rvoice
from common import BOT, IST, MEDIA, OUT, STATE, get_logger, load_config, load_control, log_event, now, read_json, write_json

log = get_logger()
QUEUE_F, POSTS_F, CHECKS_F, REELS_F = STATE / 'queue.json', STATE / 'posts.json', STATE / 'checks.json', STATE / 'reels.json'
REEL_DIR = MEDIA / 'reels'
STRICT = ('FAKE', 'OFFICIAL')


def slug(s):
    return re.sub(r'[^a-z0-9]+', '_', (s or '').lower()).strip('_')[:40]


def reels_per_day(cfg, ctrl=None):
    """control.json (panel) wins, then config.json, default 1."""
    for src in (ctrl or {}, cfg):
        if src.get('reels_per_day') is not None:
            try:
                return max(0, int(src['reels_per_day']))
            except (TypeError, ValueError):
                pass
    return 1


def reel_cfg(cfg, ctrl=None):
    """config.json "reels": {enabled, voice, speed, video_host}; control.json "voice" (panel) wins."""
    r = dict(cfg.get('reels') or {})
    v = (ctrl or {}).get('voice') or r.get('voice')
    r['voice'] = v if isinstance(v, str) and re.fullmatch(r'[abefhijpz][fm]_[a-z]+', v) else rvoice.DEFAULT_VOICE
    r.setdefault('speed', 1.0)
    return r


def reeled_keys(reels):
    """state/reels.json is {reel_id: record}; each record has the story `key`."""
    recs = reels.values() if isinstance(reels, dict) else reels
    return {r.get('key') for r in recs if isinstance(r, dict)}


def _latest(rec):
    if rec.get('story_latest'):
        return datetime.fromisoformat(rec['story_latest'])
    pubs = [s.get('published') for s in rec.get('sources') or [] if s.get('published')]
    if pubs:
        return max(datetime.fromisoformat(p) for p in pubs)
    return datetime.fromisoformat(rec['published_at']) if rec.get('published_at') else None


def today_count(reels):
    today = datetime.now(IST).date()
    recs = reels.values() if isinstance(reels, dict) else reels
    return sum(1 for r in recs if isinstance(r, dict) and r.get('built_at')
               and datetime.fromisoformat(r['built_at']).astimezone(IST).date() == today)


def candidates(cfg, ctrl, reels, queue, force_id=None):
    """[(record, reason_or_None)] best first."""
    checks = read_json(CHECKS_F, {})
    posts = read_json(POSTS_F, [])
    recs = {}
    for v in queue.values():
        if v.get('type') == 'reel':
            continue
        if v.get('status') in ('ready', 'approved', 'published'):
            recs[v['id']] = v
    for p in posts:
        if p.get('type') != 'reel':
            recs.setdefault(p['id'], p)
    queued_reel_keys = {v.get('key') for v in queue.values() if v.get('type') == 'reel'}
    max_age = timedelta(hours=cfg.get('max_story_age_hours', 36) + 12)
    done = reeled_keys(reels)
    out = []
    for r in recs.values():
        if force_id and r['id'] != force_id:
            continue
        k, label = r.get('key'), r.get('status_label')
        ck = checks.get(r.get('check_key') or k) or {}
        last = _latest(r)
        why = None
        if not k or not label:
            why = 'record has no story key / label'
        elif k in done or f'REEL|{k}' in queued_reel_keys:
            why = 'already reeled'
        elif r['id'] in ctrl.get('skip_ids', []):
            why = 'skip_ids in control.json'
        elif label in STRICT and ck.get('state') not in ('passed', 'posted'):
            why = f'{label} not through the three-check rule (state {ck.get("state")})'
        elif not force_id and (last is None or now() - last > max_age):
            why = 'story too old'
        out.append((r, why))
    out.sort(key=lambda x: (x[1] is not None, x[0].get('status') != 'published', -(x[0].get('score') or 0)))
    return out


def photo_credit(photo):
    if not photo:
        return ''
    c = f"Photo: {photo.get('artist', '?')} / {photo.get('licence', '?')} (cropped, text added), via {photo.get('source', 'Wikimedia Commons')}"
    if 'SA' in (photo.get('licence') or '').upper().replace('-', ' ').split():
        c += '. Shared under the same licence.'
    return c


def load_photo(rec):
    """The licensed photo already chosen for this story; None = brand text card."""
    ph = rec.get('photo')
    if not ph or not ph.get('url'):
        return None
    import render
    try:
        return render.download(ph['url'])
    except Exception as e:
        log.warning('reel: photo download failed (%s), using the text card', type(e).__name__)
        return None


def build_one(rec, cfg, work, placeholder=False, ctrl=None):
    from . import make_reel
    rc = reel_cfg(cfg, ctrl)
    sc = rscript.build_script(rec)
    wav = work / 'voice.wav'
    if placeholder:
        vo = rvoice.placeholder(sc['text'], wav)
    else:
        vo = rvoice.synthesize(sc['text'], wav, voice=rc['voice'], speed=float(rc['speed']))
        if vo['duration'] > rscript.MAX_S + 1:   # too long: speak a little faster once
            vo = rvoice.synthesize(sc['text'], wav, voice=rc['voice'], speed=round(float(rc['speed']) * 1.1, 2))
    photo = load_photo(rec)
    credit = photo_credit(rec.get('photo')) if photo is not None else ''
    res = make_reel.make_reel(work / 'reel.mp4', work / 'cover.jpg', wav, vo['words'], vo['duration'],
                              rec['status_label'], sc['headline'], sc['source_line'], credit, photo)
    write_json(work / 'words.json', vo['words'])
    (work / 'script.txt').write_text(sc['text'] + '\n', encoding='utf-8')
    return sc, vo, res, photo is not None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--placeholder-voice', action='store_true', help='silent audio + estimated timings (no Kokoro)')
    ap.add_argument('--id', help='queue/post id to reel')
    ap.add_argument('--force', action='store_true', help='ignore reels_per_day')
    a = ap.parse_args(argv)
    cfg, ctrl = load_config(), load_control()
    reels = read_json(REELS_F, {})
    queue = read_json(QUEUE_F, {})
    limit = reels_per_day(cfg, ctrl)
    if not a.force and not a.dry_run and today_count(reels) >= limit:
        log.info('reel: reels_per_day %d already built today', limit)
        log_event('reel_skipped', reason=f'reels_per_day {limit} reached'); return 0
    cands = candidates(cfg, ctrl, reels, queue, a.id)
    for r, why in cands[:10]:
        log.info('reel candidate %-34s %-13s %5s %s', r['id'], r.get('status_label'), r.get('score'), why or 'OK')
    ok = [r for r, why in cands if why is None]
    if not ok:
        log.info('reel: no story ready for a Reel'); log_event('reel_skipped', reason='no candidate', dry_run=a.dry_run); return 0
    rec = ok[0]
    run_id = datetime.now(IST).strftime('%Y%m%d-%H%M')
    rid = f"{run_id}-reel-{slug(rec.get('player'))[:20]}"
    work = OUT / 'reels' / rid
    work.mkdir(parents=True, exist_ok=True)
    try:
        sc, vo, res, has_photo = build_one(rec, cfg, work, a.placeholder_voice, ctrl)
    except Exception as e:
        log.exception('reel build failed: %s', e)
        log_event('reel_failed', source_id=rec['id'], player=rec.get('player'), error=f'{type(e).__name__}: {str(e)[:300]}', dry_run=a.dry_run)
        return 1
    caption = rscript.reel_caption(rec, cfg)
    (work / 'caption.txt').write_text(caption, encoding='utf-8')
    log.info('reel %s: %.1f s video, voice %s (%s timings), rendered in %.0f s -> %s',
             rid, res['seconds'], vo['voice'], vo['timing'], res['render_seconds'], work)
    if a.dry_run or a.placeholder_voice:
        log.info('reel: dry run / placeholder voice - nothing queued'); return 0

    REEL_DIR.mkdir(parents=True, exist_ok=True)
    video, cover = REEL_DIR / f'{rid}.mp4', REEL_DIR / f'{rid}.jpg'
    video.write_bytes(Path(res['video']).read_bytes()); cover.write_bytes(Path(res['cover']).read_bytes())
    vrel, crel = video.relative_to(BOT).as_posix(), cover.relative_to(BOT).as_posix()
    k = rec['key']
    # "hold" until bot.py can publish type "reel": set config.json "reels": {"enabled": true} then
    enabled = bool((cfg.get('reels') or {}).get('enabled'))
    status = ('ready' if ctrl.get('mode', 'auto') == 'auto' else 'pending') if enabled else 'hold'
    voice_meta = {kk: vo.get(kk) for kk in ('voice', 'lang', 'speed', 'engine', 'model', 'timing', 'duration')}
    item = {'id': rid, 'type': 'reel', 'story_id': rec.get('story_id'), 'key': f'REEL|{k}',
            'check_key': rec.get('check_key') or k, 'source_id': rec['id'], 'status': status,
            'status_label': rec['status_label'], 'score': rec.get('score'), 'check': rec.get('check'),
            'image': crel, 'video': vrel, 'cover': crel, 'caption': caption, 'player': rec.get('player'),
            'photo': rec.get('photo') if has_photo else None, 'sources': rec.get('sources') or [],
            'story_latest': (_latest(rec) or now()).isoformat(), 'created': now().isoformat(),
            'script': sc['text'], 'voice': voice_meta, 'duration': res['seconds'],
            'window_general': sc['window_general']}
    queue = read_json(QUEUE_F, {})        # re-read: keep anything written meanwhile
    queue[rid] = item
    write_json(QUEUE_F, queue)
    reels = read_json(REELS_F, {})
    if not isinstance(reels, dict):
        reels = {r.get('id'): r for r in reels if isinstance(r, dict)}
    reels[rid] = {'id': rid, 'key': k, 'source_id': rec['id'], 'player': rec.get('player'),
                  'status_label': rec['status_label'], 'built_at': now().isoformat(), 'status': status,
                  'video': vrel, 'cover': crel, 'seconds': res['seconds'], 'voice': vo['voice'], 'voice_file': None,
                  'script': sc['text'], 'caption': caption, 'permalink': None, 'published_at': None}
    write_json(REELS_F, reels)
    log_event('reel_built', id=rid, source_id=rec['id'], player=rec.get('player'), label=rec['status_label'],
              seconds=res['seconds'], voice=vo['voice'], timing=vo['timing'], render_seconds=res['render_seconds'],
              status=status)
    return 0


if __name__ == '__main__':
    sys.exit(main())
