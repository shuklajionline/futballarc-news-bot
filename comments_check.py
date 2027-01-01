"""Read-only check of the Instagram comments permission. Lists recent media on the
account and counts their comments. Replies to nothing, hides nothing, stores no
usernames or comment text. Writes counts to the GitHub run summary."""
import os
from datetime import datetime, timedelta, timezone

import publish
from common import SESSION, load_config


def main():
    cfg = load_config()
    tok, uid = publish._creds()
    base = publish._base(cfg)
    out = []
    try:
        media = publish._check(SESSION.get(f'{base}/{uid}/media', params={
            'fields': 'id,timestamp,media_type,comments_count', 'limit': 15, 'access_token': tok}, timeout=30)).get('data', [])
    except Exception as e:
        out.append(f'Listing media FAILED: {e}')
        media = []
    cut = datetime.now(timezone.utc) - timedelta(days=14)
    total = ok = 0
    for m in media:
        ts = datetime.strptime(m['timestamp'], '%Y-%m-%dT%H:%M:%S%z')
        if ts < cut:
            continue
        try:
            c = publish._check(SESSION.get(f"{base}/{m['id']}/comments", params={
                'fields': 'id,timestamp', 'limit': 50, 'access_token': tok}, timeout=30)).get('data', [])
            ok += 1
            total += len(c)
            out.append(f"- {m['media_type']} posted {ts:%d %b %H:%M} UTC: comments_count={m.get('comments_count')}, readable={len(c)}")
        except Exception as e:
            out.append(f"- {m['media_type']} posted {ts:%d %b}: reading comments FAILED: {e}")
    head = [f'Instagram comments check (read-only): {len(media)} recent media listed, '
            f'{ok} readable, {total} comments readable in the last 14 days.']
    text = '\n'.join(head + out)
    print(text)
    s = os.environ.get('GITHUB_STEP_SUMMARY')
    if s:
        open(s, 'a', encoding='utf-8').write(text + '\n')


if __name__ == '__main__':
    main()
