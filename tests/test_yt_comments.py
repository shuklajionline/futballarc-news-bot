# -*- coding: utf-8 -*-
"""Phase 5 tests. Run from news-bot/:  python -m unittest tests.test_yt_comments -v
Nothing here touches the network: the real YouTube client runs against a fake HTTP session
that imitates the OAuth token endpoint and the YouTube Data API v3. Claude is a fake too."""
import json, random, shutil, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import yt_comments as Y  # noqa: E402
import comment_templates as T  # noqa: E402

NOW = datetime(2027, 1, 1, 15, 0, tzinfo=timezone.utc)
CH = Y.CHANNEL_ID
LONG, SHORT, SHORT2 = 'LONGVID0001', 'SHORTVID001', 'SHORTVID002'
ACCESS = 'ya29.FAKE-ACCESS-TOKEN-123'
CREDS = ('client-id-x', 'client-secret-SHH', 'refresh-token-SHH')


def iso(hours_ago):
    return (NOW - timedelta(hours=hours_ago)).strftime('%Y-%m-%dT%H:%M:%SZ')


_n = [0]


def thread(text, vid=LONG, hours_ago=1, author='UCfan000000000000000001', name='Some Fan', replies_by=(), likes=0):
    _n[0] += 1
    cid = f'Ugx{_n[0]:05d}'
    th = {'id': cid, 'snippet': {'channelId': CH, 'videoId': vid, 'canReply': True, 'totalReplyCount': len(replies_by),
                                 'topLevelComment': {'id': cid, 'snippet': {
                                     'videoId': vid, 'textDisplay': text, 'authorDisplayName': name,
                                     'authorChannelId': {'value': author}, 'likeCount': likes,
                                     'publishedAt': iso(hours_ago)}}}}
    if replies_by:
        th['replies'] = {'comments': [{'id': f'{cid}.r{i}', 'snippet': {'authorChannelId': {'value': a},
                                                                       'authorDisplayName': 'x'}}
                                      for i, a in enumerate(replies_by)]}
    return th


def video(vid, dur='PT10M', title='January window: every deal so far', desc='', channel=CH):
    return {'id': vid, 'snippet': {'title': title, 'description': desc, 'channelId': channel,
                                   'publishedAt': '2026-12-31T12:00:00Z'},
            'contentDetails': {'duration': dur}}


DEFAULT_VIDEOS = {
    LONG: video(LONG, 'PT12M30S', 'Every January transfer: CONFIRMED / RUMOUR / FAKE',
                'All the deals so far.\nSources: https://www.bbc.co.uk/sport/football/x · Fabrizio Romano'),
    SHORT: video(SHORT, 'PT45S', 'Three free agents #shorts',
                 f'Out of contract in June.\nFull breakdown: https://youtu.be/{LONG}'),
    SHORT2: video(SHORT2, 'PT50S', 'Fixed match 1915', 'A true story. Full story: https://youtu.be/NOTOURS0001'),
}


class Resp:
    def __init__(self, code, body=None):
        self.status_code, self._b = code, body

    def json(self):
        if self._b is None:
            raise ValueError('no body')
        return self._b


def gerr(code, reason):
    return Resp(code, {'error': {'code': code, 'message': 'msg with secret-ish stuff', 'errors': [{'reason': reason}]}})


class FakeHTTP:
    """Routes requests like Google would. Records everything so tests can inspect it."""

    def __init__(self, threads=(), videos=None, pages=None, token_resp=None, moderate_resp=None, insert_resp=None,
                 threads_resp=None):
        self.pages = pages or [list(threads)]
        self.vids = dict(DEFAULT_VIDEOS if videos is None else videos)
        self.token_resp, self.moderate_resp, self.insert_resp, self.threads_resp = token_resp, moderate_resp, insert_resp, threads_resp
        self.calls, self.inserted, self.moderated, self.token_posts = [], [], [], []

    def post(self, url, data=None, params=None, json=None, headers=None, timeout=None):
        self.calls.append(('POST', url, params, headers))
        if url == Y.TOKEN_URL:
            self.token_posts.append(data)
            r = self.token_resp.pop(0) if isinstance(self.token_resp, list) else self.token_resp
            return r or Resp(200, {'access_token': ACCESS, 'expires_in': 3599, 'token_type': 'Bearer'})
        assert headers['Authorization'] == 'Bearer ' + ACCESS
        path = urlparse(url).path
        if path.endswith('/comments/setModerationStatus'):
            if self.moderate_resp:
                return self.moderate_resp
            self.moderated.append((params['id'], params['moderationStatus'])); return Resp(204)
        if path.endswith('/comments'):
            if self.insert_resp:
                return self.insert_resp
            sn = json['snippet']
            self.inserted.append((sn['parentId'], sn['textOriginal']))
            return Resp(200, {'id': sn['parentId'] + '.reply', 'snippet': sn})
        raise AssertionError(url)

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append(('GET', url, params, headers))
        assert headers['Authorization'] == 'Bearer ' + ACCESS
        path = urlparse(url).path
        if path.endswith('/commentThreads'):
            if self.threads_resp:
                return self.threads_resp
            assert params['allThreadsRelatedToChannelId'] == CH and params['order'] == 'time'
            assert params['part'] == 'snippet,replies' and params['maxResults'] == 50
            i = int(params.get('pageToken') or 0)
            body = {'items': self.pages[i]}
            if i + 1 < len(self.pages):
                body['nextPageToken'] = str(i + 1)
            return Resp(200, body)
        if path.endswith('/videos'):
            assert params['part'] == 'snippet,contentDetails'
            ids = params['id'].split(',')
            assert len(ids) <= 50
            return Resp(200, {'items': [self.vids[i] for i in ids if i in self.vids]})
        raise AssertionError(url)

    def api_calls(self, name):
        return [c for c in self.calls if urlparse(c[1]).path.endswith(name)]


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.state = self.dir / 'yt_comments.json'
        self.events, self.sleeps = [], []
        self.p1 = mock.patch.object(Y.common, 'log_event', side_effect=lambda kind, **kw: self.events.append({'kind': kind, **kw}))
        self.p2 = mock.patch.object(Y.common, 'kill_switch', return_value=None)
        self.p1.start(); self.p2.start()

    def tearDown(self):
        self.p1.stop(); self.p2.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def go(self, http, ctrl=None, claude=None, seed=1, factcheck=None, **yc):
        conf = {'enabled': True, **yc}
        client = Y.YouTube(CREDS, http=http, sleep=lambda s: None)
        return Y.run({'caption': {'model': 'claude-opus-5-6'}}, ctrl if ctrl is not None else {'youtube_comments': conf},
                     client=client, sleep=self.sleeps.append, rng=random.Random(seed), clock=lambda: NOW,
                     claude=claude or (lambda *a, **k: None), state_path=self.state,
                     factcheck=factcheck or (lambda *a, **k: None))

    def saved(self):
        s = json.loads(self.state.read_text(encoding='utf-8'))
        self.assertIsInstance(s['comments'], list)  # the panel reads a list
        return s

    def recs(self):
        return {r['comment_id']: r for r in self.saved()['comments']}

    def seed_state(self, **extra):
        self.state.write_text(json.dumps({'version': 1, 'comments': [], 'recent_templates': [], **extra}), encoding='utf-8')


# ------------------------------------------------------------------ OAuth + client

class TestClient(Base):
    def test_token_refresh(self):
        h = FakeHTTP([thread('Is this confirmed?')])
        s = self.go(h)
        self.assertEqual(s['replied'], 1)
        self.assertEqual(len(h.token_posts), 1)  # one refresh, cached for the run
        tp = h.token_posts[0]
        self.assertEqual(tp['grant_type'], 'refresh_token')
        self.assertEqual((tp['client_id'], tp['client_secret'], tp['refresh_token']), CREDS)
        # tokens never end up in state or events
        blob = self.state.read_text(encoding='utf-8') + json.dumps(self.events)
        for secret in (ACCESS,) + CREDS:
            self.assertNotIn(secret, blob)

    def test_expired_token_is_refreshed_once(self):
        h = FakeHTTP([thread('Is this confirmed?')])
        orig = h.get
        state = {'n': 0}

        def get(url, **kw):
            state['n'] += 1
            if state['n'] == 1:
                h.calls.append(('GET', url, kw.get('params'), kw.get('headers')))
                return gerr(401, 'authError')
            return orig(url, **kw)
        h.get = get
        s = self.go(h)
        self.assertEqual(len(h.token_posts), 2)
        self.assertEqual(s['replied'], 1)

    def test_bad_refresh_token(self):
        h = FakeHTTP([thread('Is this confirmed?')], token_resp=Resp(400, {'error': 'invalid_grant'}))
        s = self.go(h)
        self.assertIn('token refresh', s['error']); self.assertIn('invalid_grant', s['error'])
        self.assertEqual(h.inserted, [])
        for secret in CREDS:
            self.assertNotIn(secret, json.dumps(s) + json.dumps(self.events))

    def test_missing_credentials(self):
        with mock.patch.object(Y.common, 'secret', return_value=''):
            s = Y.run({}, {'youtube_comments': {'enabled': True}}, state_path=self.state, clock=lambda: NOW)
        self.assertEqual(s['off'], 'no credentials')
        with mock.patch.object(Y.common, 'secret', side_effect=lambda k: 'x' if k == 'YT_CLIENT_ID' else ''):
            s = Y.run({}, {'youtube_comments': {'enabled': True}}, state_path=self.state, clock=lambda: NOW)
        self.assertEqual(s['off'], 'no credentials')

    def test_builds_real_client_from_secrets(self):
        h = FakeHTTP([thread('Is this confirmed?')])
        vals = dict(zip(('YT_CLIENT_ID', 'YT_CLIENT_SECRET', 'YT_REFRESH_TOKEN'), CREDS))
        with mock.patch.object(Y.common, 'secret', side_effect=lambda k: vals.get(k, '')), \
                mock.patch.object(Y.common, 'SESSION', h):
            s = Y.run({}, {'youtube_comments': {'enabled': True}}, sleep=lambda x: None, rng=random.Random(1),
                      clock=lambda: NOW, state_path=self.state)
        self.assertEqual(s['replied'], 1); self.assertEqual(len(h.token_posts), 1)

    def test_durations_and_kind(self):
        self.assertEqual(Y.duration_seconds('PT1M5S'), 65)
        self.assertEqual(Y.duration_seconds('PT2H'), 7200)
        self.assertEqual(Y.duration_seconds('P0D'), 0)
        self.assertEqual(Y.video_info(video('a' * 11, 'PT3M'), CH)['kind'], 'short')      # 180 s
        self.assertEqual(Y.video_info(video('a' * 11, 'PT3M1S'), CH)['kind'], 'long')
        self.assertEqual(Y.video_info(video('a' * 11, 'PT8M', title='Big one #Shorts'), CH)['kind'], 'short')

    def test_sources_from_description(self):
        self.assertEqual(Y.sources_named('x', 'Sources: https://www.bbc.co.uk/sport/a · https://en.wikipedia.org/wiki/b'),
                         ['BBC', 'Wikipedia'])
        self.assertEqual(Y.sources_named('Rashford latest', 'Fabrizio Romano says talks are on.'), ['Fabrizio Romano'])
        self.assertEqual(Y.sources_named('x', 'Photos: Wikimedia Commons. Full video https://youtu.be/AAAAAAAAAAA'), [])

    def test_pacific_day(self):
        self.assertEqual(Y.pacific_date(datetime(2027, 1, 1, 7, 59, tzinfo=timezone.utc)), '2026-12-31')  # PST -8
        self.assertEqual(Y.pacific_date(datetime(2027, 1, 1, 8, 0, tzinfo=timezone.utc)), '2027-01-01')
        self.assertEqual(Y.pacific_date(datetime(2027, 7, 1, 6, 59, tzinfo=timezone.utc)), '2027-06-30')  # PDT -7
        self.assertEqual(Y.pacific_date(datetime(2027, 7, 1, 7, 0, tzinfo=timezone.utc)), '2027-07-01')


# ------------------------------------------------------------------ run()

class TestRun(Base):
    def test_listing_and_48h_filter(self):
        old = thread('Is it done?', hours_ago=50)
        page1 = [thread('Is this confirmed?', hours_ago=2), old]
        page2 = [thread('Is it real?', hours_ago=60)]
        h = FakeHTTP(pages=[page1, page2])
        s = self.go(h)
        self.assertEqual(s['checked'], 1)
        self.assertEqual(len(h.api_calls('/commentThreads')), 1)  # stopped paging: page 1 already reached 48 h
        self.assertNotIn(old['id'], self.recs())

    def test_paging_limit(self):
        pages = [[thread(f'Is {i} done?', hours_ago=1)] for i in range(10)]
        h = FakeHTTP(pages=pages)
        self.go(h, per_run_cap=0)
        self.assertEqual(len(h.api_calls('/commentThreads')), Y.MAX_PAGES)

    def test_own_channel_skip(self):
        mine = thread('New video is up!', author=CH)
        answered = thread('Is it done?', replies_by=('UCother', CH))
        other_reply = thread('Is it official?', replies_by=('UCsomeoneelse',))
        h = FakeHTTP([mine, answered, other_reply])
        s = self.go(h)
        self.assertEqual(s['checked'], 2)  # our own comment is not even counted
        self.assertEqual([p for p, _ in h.inserted], [other_reply['id']])

    def test_no_double_reply(self):
        t = thread('Is this confirmed?')
        h = FakeHTTP([t])
        self.go(h); self.go(h)
        self.assertEqual(len(h.inserted), 1)
        self.assertIn(t['id'], self.recs())

    def test_reply_request_shape(self):
        t = thread('Is this confirmed?')
        h = FakeHTTP([t])
        self.go(h)
        call = [c for c in h.calls if c[0] == 'POST' and urlparse(c[1]).path.endswith('/comments')][0]
        self.assertEqual(call[2], {'part': 'snippet'})
        self.assertEqual(h.inserted[0][0], t['id'])  # parentId = top-level comment id

    def test_priority_question_first_then_long_before_short(self):
        h = FakeHTTP([thread('love this channel', vid=LONG), thread('Is it official?', vid=SHORT),
                      thread('Is it official now?', vid=LONG)])
        self.go(h, per_run_cap=1)
        self.assertEqual(len(h.inserted), 1)
        rec = self.recs()[h.inserted[0][0]]
        self.assertEqual((rec['type'], rec['video_id'], rec['video_kind']), ('question', LONG, 'long'))
        h2 = FakeHTTP([thread('Is it official?', vid=SHORT, likes=50), thread('great fit for them', vid=LONG)])
        self.go(h2, per_run_cap=1)
        self.assertEqual(self.recs()[h2.inserted[0][0]]['video_kind'], 'short')  # type beats video kind

    def test_quota_accounting(self):
        h = FakeHTTP([thread('Is this confirmed?'), thread('Is this real?', vid=SHORT)])
        s = self.go(h)
        q = self.saved()['quota']
        self.assertEqual(q['date'], '2027-01-01')  # Pacific day
        # 1 commentThreads + 1 videos + 1 videos (the Short links LONG, already known -> no 2nd call) + 2 inserts
        self.assertEqual(len(h.api_calls('/videos')), 1)
        self.assertEqual(q['units_used'], 1 + 1 + 2 * 50)
        self.assertEqual(s['units_used'], 102)
        self.go(FakeHTTP([thread('Is it done?')]))
        self.assertEqual(self.saved()['quota']['units_used'], 102 + 52)  # adds up within the day

    def test_quota_resets_on_new_pacific_day(self):
        self.seed_state(quota={'date': '2026-12-31', 'units_used': 6999})
        s = self.go(FakeHTTP([thread('Is this confirmed?')]))
        self.assertEqual(s['replied'], 1)
        self.assertEqual(self.saved()['quota'], {'date': '2027-01-01', 'units_used': 52})

    def test_quota_low_stops_before_any_call(self):
        self.seed_state(quota={'date': '2027-01-01', 'units_used': 6560})
        h = FakeHTTP([thread('Is this confirmed?')])
        s = self.go(h)
        self.assertEqual(s['stopped'], 'quota_low')
        self.assertEqual(h.calls, [])  # not even a token refresh
        self.assertTrue(any(e.get('action') == 'quota_low' for e in self.events))

    def test_quota_low_stops_between_replies(self):
        self.seed_state(quota={'date': '2027-01-01', 'units_used': 6420})
        h = FakeHTTP([thread(f'Is deal {chr(65 + i)} done?') for i in range(4)])
        s = self.go(h)
        self.assertEqual(s['replied'], 1); self.assertEqual(s['stopped'], 'quota_low')
        self.assertLessEqual(self.saved()['quota']['units_used'], Y.DAILY_BUDGET - Y.QUOTA_FLOOR)
        self.assertEqual(len(self.recs()), 1)  # the rest is left for tomorrow

    def test_quota_exceeded_from_google(self):
        h = FakeHTTP([thread('Is this confirmed?')], threads_resp=gerr(403, 'quotaExceeded'))
        s = self.go(h)
        self.assertEqual(s['stopped'], 'quota_low')
        self.assertEqual(self.saved()['quota']['units_used'], Y.DAILY_BUDGET)  # no more tries today
        h2 = FakeHTTP([thread('Is this confirmed?')])
        self.go(h2)
        self.assertEqual(h2.calls, [])

    def test_caps(self):
        many = [thread(f'Is deal {chr(65 + i)} done?', vid=(LONG, SHORT)[i % 2]) for i in range(8)]
        h = FakeHTTP(many)
        s = self.go(h, per_run_cap=3)
        self.assertEqual(s['replied'], 3); self.assertEqual(s['stopped'], 'per_run_cap')
        self.assertEqual(len(self.sleeps), 2)  # sleep between replies only
        self.assertTrue(all(20 <= x <= 90 for x in self.sleeps))
        s2 = self.go(FakeHTTP([thread('Is it done now?')]), hourly_cap=3)
        self.assertEqual((s2['replied'], s2.get('stopped')), (0, 'hourly_cap'))
        s3 = self.go(FakeHTTP([thread('Is it done yet?')]), daily_cap=3)
        self.assertEqual(s3.get('stopped'), 'daily_cap')
        self.assertEqual(Y.settings({'youtube_comments': {'daily_cap': 500}})['daily_cap'], 100)
        self.assertEqual(Y.settings({})['hourly_cap'], 20)
        self.assertFalse(Y.settings({})['enabled'])

    def test_sleep_budget(self):
        vids = {f'VIDEO{i:06d}': video(f'VIDEO{i:06d}') for i in range(6)}
        h = FakeHTTP([thread(f'Is {chr(65 + i)} done?', vid=f'VIDEO{i % 6:06d}') for i in range(12)], videos=vids)
        with mock.patch.object(Y.C, 'SLEEP_BUDGET', 100):
            s = self.go(h, per_run_cap=12)
        self.assertLessEqual(sum(self.sleeps), 100)
        self.assertEqual(s.get('stopped'), 'sleep budget')

    def test_hate_held_and_flagged(self):
        t = thread('you are an idiot admin, shut up')
        h = FakeHTTP([t])
        s = self.go(h)
        self.assertEqual(h.moderated, [(t['id'], 'heldForReview')]); self.assertEqual(h.inserted, [])
        rec = self.recs()[t['id']]
        self.assertTrue(rec['held']); self.assertTrue(rec['flagged']); self.assertIsNone(rec['reply'])
        self.assertEqual(rec['text_excerpt'], '[hidden: abusive]')
        self.assertEqual((s['held'], s['flagged']), (1, 1))
        self.assertNotIn('idiot', self.state.read_text(encoding='utf-8'))

    def test_moderation_403_only_flagged(self):
        t = thread("I'll kill you")
        sp = thread('follow me for promo, check my channel')
        h = FakeHTTP([t, sp], moderate_resp=gerr(403, 'forbidden'))
        s = self.go(h)
        self.assertEqual(h.inserted, []); self.assertEqual(h.moderated, [])
        r1, r2 = self.recs()[t['id']], self.recs()[sp['id']]
        self.assertFalse(r1['held']); self.assertTrue(r1['flagged']); self.assertEqual(r1['flag_reason'], 'abusive or threatening')
        self.assertFalse(r2['held']); self.assertTrue(r2['flagged']); self.assertEqual(r2['text_excerpt'], '[hidden: spam]')
        self.assertEqual((s['held'], s['flagged']), (0, 2))
        self.assertEqual(len([e for e in self.events if e.get('action') == 'moderation_denied']), 2)

    def test_spam(self):
        obvious = thread('Earn money daily, DM me for promo https://bit.ly/abc')
        plain = thread('sub4sub anyone? follow me')
        h = FakeHTTP([obvious, plain])
        s = self.go(h)
        self.assertEqual(sorted(h.moderated), sorted([(obvious['id'], 'rejected'), (plain['id'], 'heldForReview')]))
        self.assertEqual(h.inserted, [])
        for cid in (obvious['id'], plain['id']):
            rec = self.recs()[cid]
            self.assertTrue(rec['held']); self.assertFalse(rec['flagged']); self.assertEqual(rec['text_excerpt'], '[hidden: spam]')
        self.assertEqual(s['held'], 2)
        self.assertNotIn('bit.ly', self.state.read_text(encoding='utf-8'))

    def test_hinglish_and_spanish_replies(self):
        vids = {LONG: video(LONG, desc='No sources line here.')}
        hi, es = thread('bhai ye sach mein hai kya?'), thread('¿Es verdad que el fichaje está cerrado?')
        h = FakeHTTP([hi, es], videos=vids)
        self.go(h)
        msgs = dict(h.inserted)
        self.assertIn(msgs[hi['id']], Y.EXTRA['hi']['general'])
        self.assertIn(msgs[es['id']], Y.EXTRA['es']['general'])
        self.assertEqual({r['lang'] for r in self.recs().values()}, {'hi', 'es'})

    def test_disagreement_names_source_and_recheck_flagged(self):
        plain, newer = thread('this is fake'), thread('fake, Sky Sports just confirmed he signed elsewhere')
        h = FakeHTTP([plain, newer])
        s = self.go(h)
        msgs = dict(h.inserted)
        # "this is fake" is a factual claim: without checked data it is flagged, never answered generically
        self.assertNotIn(plain['id'], msgs)
        self.assertEqual(self.recs()[plain['id']]['flag_reason'], 'needs a fact check')
        self.assertIn('BBC', msgs[newer['id']])      # names the source from the description
        self.assertEqual(self.recs()[newer['id']]['flag_reason'], 'recheck requested')
        self.assertEqual(s['flagged'], 2)
        # with checked data it gets a data-backed reply
        fc = lambda *a, **k: {'claim': 'video is fake', 'verdict': 'wrong', 'reply': 'Fair to ask! BBC reported it on 31 Dec 👀',
                              'evidence_used': [{'fact': 'BBC report 31 Dec', 'source': 'BBC Sport'}]}
        self.state.unlink(missing_ok=True)
        h3 = FakeHTTP([thread('this is fake')])
        self.go(h3, factcheck=fc)
        self.assertIn('31 Dec', h3.inserted[0][1])
        # no source named -> calm reply without inventing one
        self.state.unlink(missing_ok=True)
        h2 = FakeHTTP([thread('you are wrong about him, rubbish take')], videos={LONG: video(LONG, desc='Our predictions.')})
        self.go(h2, factcheck=lambda *a, **k: None)
        self.assertEqual(h2.inserted, [])   # a claim with no data: flagged, not answered

    def test_links_rule(self):
        ask_short = thread('where is the full video?', vid=SHORT)
        ask_short2 = thread('full video link?', vid=SHORT2)
        normal = thread('Is this real?', vid=SHORT)
        h = FakeHTTP([ask_short, ask_short2, normal])
        self.go(h)
        msgs = dict(h.inserted)
        self.assertIn(f'https://youtu.be/{LONG}', msgs[ask_short['id']])   # our long video linked from the Short
        self.assertNotIn('http', msgs[ask_short2['id']])                   # linked video is not ours -> no link
        self.assertIn(msgs[ask_short2['id']], Y.EXTRA['en']['video_nolink'])
        self.assertNotIn('http', msgs[normal['id']])
        self.assertNotIn(T.VIDEO_URL, json.dumps(msgs))
        # Claude may not slip in another link
        evil = lambda *a, **k: {'type': 'question', 'language': 'en', 'reply': 'Watch https://youtu.be/AAAAAAAAAAA now', 'skip': False}
        h2 = FakeHTTP([thread('Is it true?')])
        self.go(h2, claude=evil)
        self.assertNotIn('http', h2.inserted[0][1])
        self.assertEqual(Y.sanitize('see https://youtu.be/AAAAAAAAAAA and www.x.com ok #hash @bob'), 'see and ok')
        self.assertEqual(Y.sanitize('Here: https://youtu.be/' + LONG, 'https://youtu.be/' + LONG), 'Here: https://youtu.be/' + LONG)

    def test_no_usernames_written(self):
        names = ['Secret Person', 'Another Human']
        ids = ['UCsecretchannel0000001', 'UCsecretchannel0000002']
        h = FakeHTTP([thread('Is it done? @another.person look', name=names[0], author=ids[0]),
                      thread('great fit for barca', name=names[1], author=ids[1]),
                      thread('follow me for promo', name='Spam King', author='UCspamspamspam00000001')])
        self.go(h)
        blob = self.state.read_text(encoding='utf-8') + json.dumps(self.events)
        for u in names + ids + ['Spam King', 'UCspamspamspam00000001', 'another.person', 'Some Fan']:
            self.assertNotIn(u.lower(), blob.lower())
        self.assertNotIn('@', blob)
        allowed = {'comment_id', 'video_id', 'video_kind', 'timestamp', 'lang', 'type', 'text_excerpt', 'reply',
                   'replied_at', 'held', 'flagged', 'flag_reason'}
        for rec in self.saved()['comments']:
            self.assertEqual(set(rec), allowed)
            self.assertLessEqual(len(rec['text_excerpt']), 80)
        self.assertEqual(set(self.saved()), {'version', 'quota', 'comments', 'recent_templates'})
        for e in self.events:
            self.assertEqual(e['kind'], 'yt_comment')
            self.assertFalse({'author', 'username', 'authorDisplayName', 'authorChannelId'} & set(e))

    def test_template_variety_24h(self):
        vids = {f'VIDEO{i:06d}': video(f'VIDEO{i:06d}') for i in range(9)}
        h = FakeHTTP([thread('love this channel, keep it up', vid=f'VIDEO{i:06d}') for i in range(9)], videos=vids)
        with mock.patch.dict(Y.REPLY_CHANCE, {'praise': 1.0}), mock.patch.object(Y.C, 'SLEEP_BUDGET', 10_000):
            self.go(h, per_run_cap=20)
        texts = [m for _, m in h.inserted]
        self.assertEqual(len(texts), len(set(texts)), texts)
        self.assertEqual(len(texts), len(T.TEMPLATES['en']['friendly']['praise']))

    def test_templates_render_for_all_facts(self):
        import re
        for lang in T.LANGS:
            for facts in ({}, {'date': '31 Dec'}, {'source': 'BBC', 'date': '31 Dec'}):
                for tone in T.TONES:
                    for kind in T.KINDS:
                        if kind == 'video':
                            continue
                        tid, out = Y.pick_template(lang, tone, kind, facts, [], random.Random(0), NOW)
                        self.assertTrue(out, (lang, tone, kind, facts))
                        self.assertNotIn('{', out); self.assertNotIn('#', out); self.assertNotIn('http', out)
                        self.assertIsNone(re.search(r'\brumou?r\b|\bofficial\b', out.lower()) if kind == 'question' else None)

    def test_story_video_light_replies_only(self):
        sid = 'CLIQARC0001'
        vids = {sid: video(sid, 'PT2M10S', 'THE CLIQ ARC · EPISODE 3 #shorts', 'Jasey and the Cliq are back.')}
        q, praise = thread('is this real?', vid=sid), thread('love this series, keep it up', vid=sid)
        h = FakeHTTP([q, praise], videos=vids)
        with mock.patch.dict(Y.REPLY_CHANCE, {'praise': 1.0}):
            self.go(h)
        self.assertEqual([p for p, _ in h.inserted], [praise['id']])  # no news-style answer on fiction
        self.assertIsNone(self.recs()[q['id']]['reply'])
        self.assertEqual(self.recs()[q['id']]['video_kind'], 'short')

    def test_other_channel_video_ignored_and_no_video_info(self):
        h = FakeHTTP([thread('Is it done?', vid='FOREIGN0001')], videos={'FOREIGN0001': video('FOREIGN0001', channel='UCother')})
        s = self.go(h)
        self.assertEqual(h.inserted, [])

    def test_reply_permanent_error_not_retried(self):
        t = thread('Is this confirmed?')
        h = FakeHTTP([t], insert_resp=gerr(403, 'commentsDisabled'))
        s = self.go(h)
        self.assertEqual(s['replied'], 0)
        self.assertIn(t['id'], self.recs())  # stored: not tried again
        self.assertEqual(len([c for c in h.calls if c[0] == 'POST' and 'comments' in c[1]]), 1)

    def test_network_error_left_for_next_run(self):
        h = FakeHTTP([thread('Is this confirmed?')], insert_resp=Resp(503, {}))
        s = self.go(h)
        self.assertEqual(s['replied'], 0); self.assertEqual(self.recs(), {})

    def test_disabled_and_kill_switch(self):
        h = FakeHTTP([thread('Is it done?')])
        s = self.go(h, ctrl={})
        self.assertEqual(s['off'], 'disabled in control.json'); self.assertEqual(h.calls, [])
        with mock.patch.object(Y.common, 'kill_switch', return_value='STOP file present'):
            s = self.go(h)
        self.assertEqual(s['off'], 'STOP file present'); self.assertEqual(h.calls, [])

    def test_never_raises(self):
        with mock.patch.object(Y, '_run', side_effect=ValueError('bad')):
            s = Y.run({}, {})
        self.assertEqual(s['error'], 'ValueError')

    def test_claude_used_and_hate_from_claude(self):
        good = lambda *a, **k: {'type': 'question', 'language': 'en', 'reply': 'Still talks for now, BBC has it in the video.', 'skip': False}
        h = FakeHTTP([thread('Is it real?')])
        self.go(h, claude=good)
        self.assertEqual(h.inserted[0][1], 'Still talks for now, BBC has it in the video.')
        hate = lambda *a, **k: {'type': 'hate', 'language': 'en', 'reply': '', 'skip': False}
        h2 = FakeHTTP([thread('what a take')])
        s = self.go(h2, claude=hate)
        self.assertEqual((len(h2.inserted), len(h2.moderated), s['flagged']), (0, 1, 1))

    def test_claude_reply_without_key_returns_none(self):
        with mock.patch.object(Y.common, 'secret', return_value=''):
            self.assertIsNone(Y.claude_reply('hi', 'debate', 'en', {}, 'friendly', {}))


if __name__ == '__main__':
    unittest.main()
