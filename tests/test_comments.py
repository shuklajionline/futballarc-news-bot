# -*- coding: utf-8 -*-
"""Phase 4 tests. Run from news-bot/:  python -m unittest tests.test_comments -v
Nothing here touches the network: the Graph API and Claude are fakes."""
import json, random, shutil, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import comments as C  # noqa: E402
import comment_templates as T  # noqa: E402

NOW = datetime(2027, 1, 1, 15, 0, tzinfo=timezone.utc)
ME = 'futballarc'


def ts(hours_ago):
    return (NOW - timedelta(hours=hours_ago)).strftime('%Y-%m-%dT%H:%M:%S+0000')


def post(mid='M1', label='RUMOUR', player='Marcus Rashford', days_ago=1):
    return {'id': f'p-{mid}', 'key': f'Q1|{label}|Barcelona', 'player': player, 'status_label': label,
            'caption': 'x', 'media_id': mid, 'permalink': f'https://instagram.com/p/{mid}',
            'published_at': (NOW - timedelta(days=days_ago)).isoformat(),
            'sources': [{'outlet': 'BBC Sport', 'title': 'Rashford linked', 'link': 'https://bbc.co.uk/x',
                         'published': '2026-12-30T10:00:00+00:00', 'lang': 'en', 'tier': 1},
                        {'outlet': 'Fabrizio Romano (via Google News)', 'title': 'Rashford talks', 'link': 'https://x',
                         'published': '2026-12-31T09:00:00+00:00', 'lang': 'en', 'tier': 1}]}


_n = [0]


def cm(text, user='fan_one', hours_ago=1, replies=None, likes=0):
    _n[0] += 1
    c = {'id': f'c{_n[0]}', 'text': text, 'timestamp': ts(hours_ago), 'username': user, 'like_count': likes}
    if replies:
        c['replies'] = {'data': [{'id': f'r{_n[0]}', 'username': u} for u in replies]}
    return c


class FakeGraph:
    def __init__(self, by_media, fail_reply=None):
        self.by_media, self.replies, self.hidden, self.fail_reply = by_media, [], [], fail_reply

    def username(self):
        return ME

    posts = ()            # set by Base.go(): the bot's posts.json
    extra_media = ()      # posts/Reels the bot didn't make: dicts with id, caption, timestamp

    def media(self):
        out = []
        for p in self.posts:
            ts = datetime.fromisoformat(p['published_at']).strftime('%Y-%m-%dT%H:%M:%S+0000')
            out.append({'id': p['media_id'], 'caption': p.get('caption', ''), 'timestamp': ts,
                        'comments_count': len(self.by_media.get(p['media_id'], []))})
        for m in self.extra_media:
            out.append({**m, 'comments_count': len(self.by_media.get(m['id'], []))})
        return out

    def comments(self, mid):
        return list(self.by_media.get(mid, []))

    def reply(self, cid, msg):
        if self.fail_reply:
            raise self.fail_reply
        self.replies.append((cid, msg)); return 'rid-' + cid

    def hide(self, cid):
        self.hidden.append(cid); return {'success': True}


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.state = self.dir / 'comments.json'
        self.posts = self.dir / 'posts.json'
        self.events = []
        self.p1 = mock.patch.object(C.common, 'log_event', side_effect=lambda kind, **kw: self.events.append({'kind': kind, **kw}))
        self.p2 = mock.patch.object(C.common, 'kill_switch', return_value=None)
        self.p1.start(); self.p2.start()
        self.sleeps = []

    def tearDown(self):
        self.p1.stop(); self.p2.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def go(self, graph, posts=None, ctrl=None, claude=None, seed=1, catchup=False, factcheck=None):
        posts = posts if posts is not None else [post()]
        self.posts.write_text(json.dumps(posts), encoding='utf-8')
        graph.posts = posts
        if not catchup and not self.state.exists():   # most tests: catch-up already done, 48 h window
            self.state.write_text(json.dumps({'version': 1, 'comments': [], 'recent_templates': [],
                                              'catchup_done': NOW.isoformat()}), encoding='utf-8')
        return C.run({'caption': {'model': 'claude-opus-5-6'}}, ctrl if ctrl is not None else {'comments': {}},
                     client=graph, sleep=self.sleeps.append, rng=random.Random(seed), clock=lambda: NOW,
                     claude=claude or (lambda *a, **k: None), state_path=self.state, posts_path=self.posts,
                     factcheck=factcheck or (lambda *a, **k: None))

    def saved(self):
        s = json.loads(self.state.read_text(encoding='utf-8'))
        self.assertIsInstance(s['comments'], list)  # the panel reads a list
        return {'comments': {r['comment_id']: r for r in s['comments']}}


# ------------------------------------------------------------------ classification

class TestClassify(unittest.TestCase):
    def t(self, text, label='RUMOUR'):
        return C.classify(text, label)[0]

    def test_english(self):
        self.assertEqual(self.t('Is this confirmed?'), 'question')
        self.assertEqual(self.t('He would be a great fit at Barca'), 'debate')
        self.assertEqual(self.t('what a player he is'), 'debate')
        self.assertEqual(self.t('Best page for transfer news, keep it up'), 'praise')
        self.assertEqual(self.t('This is fake news'), 'disagreement')
        self.assertEqual(self.t('😂😂🔥'), 'joke')
        self.assertEqual(self.t('Follow me for daily promo, check my page'), 'spam')
        self.assertEqual(self.t('Great news! Earn money at www.cashfast.xyz'), 'spam')
        self.assertEqual(self.t('you are an idiot admin'), 'hate')
        self.assertEqual(self.t("I'll kill you"), 'hate')
        self.assertEqual(self.t('@mate @other'), 'tag')

    def test_hinglish(self):
        self.assertEqual(self.t('bhai ye deal kab hogi'), 'question')
        self.assertEqual(self.t('ye khabar galat hai bhai'), 'disagreement')
        self.assertEqual(self.t('bahut badhiya page hai'), 'praise')
        self.assertEqual(self.t('madarchod admin'), 'hate')
        self.assertEqual(C.detect_lang('bhai ye deal kab hogi'), 'hi')
        self.assertEqual(C.detect_lang('यह डील कब होगी'), 'hi')

    def test_spanish(self):
        self.assertEqual(self.t('¿Es verdad esto?'), 'question')
        self.assertEqual(self.t('Esto es mentira'), 'disagreement')
        self.assertEqual(self.t('Buen trabajo, me encanta la página'), 'praise')
        self.assertEqual(self.t('eres un idiota'), 'hate')
        self.assertEqual(C.detect_lang('¿Es verdad que el fichaje está cerrado?'), 'es')
        self.assertEqual(C.detect_lang('Is this deal done?'), 'en')

    def test_subkinds(self):
        self.assertEqual(C.classify('How much is the fee?')[2], 'claim')  # a fact question needs data
        self.assertEqual(C.classify('where is the full video')[2], 'video')
        self.assertEqual(C.classify('fake, Romano just confirmed he signed')[1], 'recheck requested')
        self.assertEqual(C.classify('fake, see https://bbc.co.uk/sport/x')[1], 'recheck requested')

    def test_fake_label_agreement(self):
        self.assertNotEqual(C.classify('knew it was fake lol', 'FAKE')[0], 'disagreement')
        self.assertEqual(C.classify('knew it was fake all along', 'FAKE')[0], 'debate')

    def test_blocked_words(self):
        self.assertEqual(C.classify('total banana take', blocked=['banana'])[:2], ('hate', 'blocked word'))

    def test_excerpt_strips(self):
        e = C.clean_excerpt('@someone look at https://x.com/y mail me a@b.com ' + 'z' * 200)
        self.assertNotIn('@', e); self.assertNotIn('http', e); self.assertLessEqual(len(e), 80)


# ------------------------------------------------------------------ run()

class TestRun(Base):
    def test_own_comment_and_already_answered_skipped(self):
        g = FakeGraph({'M1': [cm('New post up', user=ME), cm('Is it done?', replies=['FutballArc'])]})
        s = self.go(g)
        self.assertEqual(g.replies, [])
        self.assertEqual(s['checked'], 1)  # our own comment is not even counted
        self.assertEqual(s['skipped'], 1)

    def test_no_double_reply(self):
        c = cm('Is this confirmed?')
        g = FakeGraph({'M1': [c]})
        self.go(g); self.go(g)
        self.assertEqual(len(g.replies), 1)
        self.assertIn(c['id'], self.saved()['comments'])

    def test_question_answer_uses_facts(self):
        g = FakeGraph({'M1': [cm('Is this confirmed?')]})
        self.go(g)
        msg = g.replies[0][1]
        self.assertTrue('Fabrizio Romano' in msg or 'rumour' in msg.lower(), msg)
        self.assertNotIn('#', msg); self.assertNotIn('http', msg)

    def test_spanish_and_hinglish_reply_language(self):
        g = FakeGraph({'M1': [cm('¿Es verdad que el fichaje está cerrado?')], 'M2': [cm('bhai ye sach mein hai kya?')]})
        self.go(g, posts=[post('M1'), post('M2')])
        msgs = dict(g.replies)
        es = [m for m in msgs.values() if 'rumor' in m.lower() and 'rumour' not in m.lower()]
        hi = [m for m in msgs.values() if 'khabar' in m.lower() or 'hisaab' in m.lower() or 'source' in m.lower()]
        self.assertTrue(es, msgs); self.assertTrue(hi, msgs)
        langs = {v['lang'] for v in self.saved()['comments'].values()}
        self.assertEqual(langs, {'es', 'hi'})

    def test_video_link_only_when_asked(self):
        g = FakeGraph({'M1': [cm('where can I watch the full video?'), cm('Is this real?')]})
        self.go(g)
        with_link = [m for _, m in g.replies if T.VIDEO_URL in m]
        self.assertEqual(len(with_link), 1)

    def test_caps(self):
        many = [cm(f'Is deal {chr(65 + i)} done?') for i in range(12)]
        g = FakeGraph({'M1': many[:4], 'M2': many[4:8], 'M3': many[8:]})
        posts = [post('M1'), post('M2'), post('M3')]
        s = self.go(g, posts=posts, ctrl={'comments': {'per_run_cap': 5}})
        self.assertEqual(s['replied'], 5)
        self.assertEqual(len(self.sleeps), 4)  # sleep between replies only
        self.assertTrue(all(20 <= x <= 90 for x in self.sleeps))
        # per-post cap 3 per run
        per = {}
        for cid, _ in g.replies:
            mid = self.saved()['comments'][cid]['media_id']; per[mid] = per.get(mid, 0) + 1
        self.assertTrue(all(v <= C.PER_POST_RUN_CAP for v in per.values()))
        # hourly cap counted from state
        g2 = FakeGraph({'M1': [cm('Is it done now?')]})
        s2 = self.go(g2, posts=posts, ctrl={'comments': {'hourly_cap': 5}})
        self.assertEqual(s2['replied'], 0); self.assertEqual(s2.get('stopped'), 'hourly_cap')
        s3 = self.go(g2, posts=posts, ctrl={'comments': {'daily_cap': 5}})
        self.assertEqual(s3.get('stopped'), 'daily_cap')

    def test_sleep_budget_stops_early(self):
        g = FakeGraph({'M1': [cm(f'Is {chr(65 + i)} done?') for i in range(3)], 'M2': [cm(f'Is {chr(65 + i)} ok?') for i in range(3)],
                       'M3': [cm(f'Is {chr(65 + i)} real?') for i in range(3)], 'M4': [cm(f'Is {chr(65 + i)} true?') for i in range(3)]})
        with mock.patch.object(C, 'SLEEP_BUDGET', 100):
            s = self.go(g, posts=[post(m) for m in ('M1', 'M2', 'M3', 'M4')], ctrl={'comments': {'per_run_cap': 12}})
        self.assertLessEqual(sum(self.sleeps), 100)
        self.assertEqual(s.get('stopped'), 'sleep budget')

    def test_priority_questions_first(self):
        g = FakeGraph({'M1': [cm('love this page'), cm('great fit for them'), cm('Is it official?')]})
        self.go(g, ctrl={'comments': {'per_run_cap': 1}})
        self.assertEqual(len(g.replies), 1)
        self.assertEqual(self.saved()['comments'][g.replies[0][0]]['type'], 'question')

    def test_spam_hidden_not_replied(self):
        c = cm('Earn money daily, DM me for promo https://bit.ly/abc')
        g = FakeGraph({'M1': [c]})
        s = self.go(g)
        self.assertEqual(g.hidden, [c['id']]); self.assertEqual(g.replies, [])
        rec = self.saved()['comments'][c['id']]
        self.assertTrue(rec['hidden']); self.assertFalse(rec['flagged']); self.assertEqual(s['hidden'], 1)
        self.assertNotIn('bit.ly', json.dumps(self.saved()))

    def test_hate_hidden_and_flagged(self):
        c = cm('you are an idiot admin, shut up')
        g = FakeGraph({'M1': [c]})
        s = self.go(g)
        self.assertEqual(g.hidden, [c['id']]); self.assertEqual(g.replies, [])
        rec = self.saved()['comments'][c['id']]
        self.assertTrue(rec['hidden']); self.assertTrue(rec['flagged']); self.assertIsNone(rec['reply'])
        self.assertEqual((s['hidden'], s['flagged']), (1, 1))
        self.assertNotIn('idiot', json.dumps(self.saved()))

    def test_fake_claim_flagged_calm_reply(self):
        c = cm('This is fake, Sky Sports just confirmed he signed elsewhere')
        g = FakeGraph({'M1': [c]})
        s = self.go(g)
        rec = self.saved()['comments'][c['id']]
        self.assertTrue(rec['flagged']); self.assertEqual(rec['flag_reason'], 'recheck requested')
        self.assertEqual(s['flagged'], 1)
        msg = g.replies[0][1]
        self.assertIn('Fabrizio Romano', msg)  # names the source...
        self.assertIn('31 Dec', msg)           # ...and its date
        plain = json.loads(self.posts.read_text(encoding='utf-8'))
        self.assertEqual(plain[0]['caption'], 'x')  # the post is not edited

    def test_plain_disagreement_gets_a_data_backed_reply(self):
        c = cm('this is fake')
        g = FakeGraph({'M1': [c]})
        fc = lambda *a, **k: {'claim': 'post is fake', 'verdict': 'wrong', 'reply': 'Fair to ask! BBC Sport and Romano both reported it on 31 Dec 👀',
                              'evidence_used': [{'fact': 'reported 31 Dec', 'source': 'BBC Sport'}]}
        self.go(g, factcheck=fc)
        self.assertFalse(self.saved()['comments'][c['id']]['flagged'])
        self.assertEqual(len(g.replies), 1)

    def test_plain_disagreement_without_data_is_flagged_not_answered(self):
        c = cm('this is fake')
        g = FakeGraph({'M1': [c]})
        self.go(g)
        self.assertTrue(self.saved()['comments'][c['id']]['flagged'])
        self.assertEqual(g.replies, [])

    def test_template_variety_24h(self):
        cs = [cm('love this page, keep it up') for _ in range(9)]
        posts = [post(f'M{i}') for i in range(9)]
        g = FakeGraph({f'M{i}': [cs[i]] for i in range(9)})
        with mock.patch.dict(C.REPLY_CHANCE, {'praise': 1.0}), mock.patch.object(C, 'SLEEP_BUDGET', 10_000):
            self.go(g, posts=posts, ctrl={'comments': {'per_run_cap': 20}})
        texts = [m for _, m in g.replies]
        self.assertEqual(len(texts), len(set(texts)), texts)       # never the same thanks twice
        self.assertEqual(len(texts), len(T.TEMPLATES['en']['friendly']['praise']))  # 6 used, rest skipped

    def test_template_counts(self):
        for lang, need in (('en', 6), ('hi', 3), ('es', 3)):
            for tone in T.TONES:
                for kind in T.KINDS:
                    self.assertGreaterEqual(len(T.TEMPLATES[lang][tone][kind]), need, (lang, tone, kind))
        facts = C.post_facts(post(), 'en')
        for lang in T.LANGS:
            f = C.post_facts(post(), lang)
            for tone in T.TONES:
                for kind in T.KINDS:
                    for tpl in T.TEMPLATES[lang][tone][kind]:
                        out = C.sanitize(tpl.format(**f))
                        self.assertNotIn('#', out); self.assertNotIn('\u2014', out)
                        self.assertLessEqual(len(out), C.MAX_REPLY_LEN)
        self.assertEqual(facts['source'], 'Fabrizio Romano')

    def test_json_safety_no_usernames(self):
        users = ['secret_user_42', 'another.person', 'Third_Fan']
        g = FakeGraph({'M1': [cm('Is it done? @another.person look', user=users[0]),
                              cm('great fit for barca', user=users[1]),
                              cm('fake!! check https://t.co/abc', user=users[2]),
                              cm('follow me for promo', user='spammer_x')]})
        self.go(g)
        blob = self.state.read_text(encoding='utf-8') + json.dumps(self.events)
        for u in users + ['spammer_x', 'fan_one']:
            self.assertNotIn(u.lower(), blob.lower())
        self.assertNotIn('@', blob.replace('@futballarc', ''))
        allowed = {'comment_id', 'media_id', 'timestamp', 'lang', 'type', 'text_excerpt', 'reply', 'replied_at',
                   'hidden', 'flagged', 'flag_reason'}
        for rec in self.saved()['comments'].values():
            self.assertEqual(set(rec), allowed)
            self.assertLessEqual(len(rec['text_excerpt']), 80)
        for e in self.events:
            self.assertNotIn('username', e)

    def test_old_comments_and_old_posts_ignored(self):
        g = FakeGraph({'M1': [cm('Is it done?', hours_ago=50)], 'M9': [cm('Is it done?')]})
        s = self.go(g, posts=[post('M1'), post('M9', days_ago=70)])
        self.assertEqual((s['checked'], len(g.replies)), (0, 0))

    def test_disabled_and_kill_switch(self):
        g = FakeGraph({'M1': [cm('Is it done?')]})
        s = self.go(g, ctrl={'comments': {'enabled': False}})
        self.assertEqual(g.replies, []); self.assertIn('off', s)
        with mock.patch.object(C.common, 'kill_switch', return_value='STOP file present'):
            s = self.go(g)
        self.assertEqual(g.replies, []); self.assertEqual(s['off'], 'STOP file present')

    def test_network_errors_never_crash(self):
        class Broken(FakeGraph):
            def comments(self, mid):
                raise ConnectionError('boom')
        s = self.go(Broken({}))
        self.assertEqual(s['replied'], 0)
        g = FakeGraph({'M1': [cm('Is it done?')]}, fail_reply=TimeoutError('slow'))
        s = self.go(g)
        self.assertEqual(s['replied'], 0)
        self.assertEqual(self.saved()['comments'], {})  # left for the next run

        class NoUser(FakeGraph):
            def username(self):
                raise ConnectionError('x')
        s = self.go(NoUser({'M1': [cm('Is it done?')]}))
        self.assertEqual(s.get('error'), 'username')
        with mock.patch.object(C, '_run', side_effect=ValueError('bad')):
            s = C.run({}, {}, client=g)
        self.assertEqual(s['error'], 'ValueError')

    def test_claude_used_when_valid_and_fallback_when_bad(self):
        good = lambda *a, **k: {'type': 'question', 'language': 'en', 'reply': 'Still a rumour for now, BBC and Romano have it.', 'skip': False}
        g = FakeGraph({'M1': [cm('Is it real?')]})
        self.go(g, claude=good)
        self.assertEqual(g.replies[0][1], 'Still a rumour for now, BBC and Romano have it.')
        bad = lambda *a, **k: {'type': 'question', 'language': 'en', 'reply': 'Done for €80m! #transfer https://x.y', 'skip': False}
        g = FakeGraph({'M1': [cm('Is it done?')]})
        self.go(g, claude=bad)
        self.assertNotIn('€', g.replies[0][1]); self.assertNotIn('#', g.replies[0][1])

        def boom(*a, **k):
            raise RuntimeError('api down')
        g = FakeGraph({'M1': [cm('Is it true?')]})
        self.go(g, claude=boom)
        self.assertEqual(len(g.replies), 1)
        hate = lambda *a, **k: {'type': 'hate', 'language': 'en', 'reply': '', 'skip': False}
        g = FakeGraph({'M1': [cm('what a take')]})
        s = self.go(g, claude=hate)
        self.assertEqual((len(g.replies), len(g.hidden), s['flagged']), (0, 1, 1))

    def test_claude_reply_without_key_returns_none(self):
        with mock.patch.object(C.common, 'secret', return_value=''):
            self.assertIsNone(C.claude_reply('hi', 'debate', 'en', C.post_facts(post()), 'friendly', {}))


class FakeResp:
    def __init__(self, code, body):
        self.status_code, self._b = code, body

    def json(self):
        return self._b


class TestGraphClient(unittest.TestCase):
    """The real client, with publish creds and the HTTP session mocked: no network."""
    def make(self, responses):
        import publish
        calls = []

        def fake(url, **kw):
            calls.append((url, kw)); r = responses.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
        sess = mock.Mock(get=mock.Mock(side_effect=fake), post=mock.Mock(side_effect=fake))
        patches = [mock.patch.object(publish, '_creds', return_value=('TOKEN123456', 'UID1')),
                   mock.patch.object(C.common, 'SESSION', sess)]
        for x in patches:
            x.start(); self.addCleanup(x.stop)
        g = C.Graph({'instagram': {'api': 'facebook', 'graph_version': 'v23.0'}}, sleep=lambda s: None)
        return g, calls

    def test_retry_then_ok_and_endpoints(self):
        g, calls = self.make([ConnectionError('x'), FakeResp(500, {}), FakeResp(200, {'username': 'FutballArc'}),
                              FakeResp(200, {'data': [{'id': 'c1'}], 'paging': {}}),
                              FakeResp(200, {'id': 'r1'}), FakeResp(200, {'success': True})])
        self.assertEqual(g.username(), 'futballarc')
        self.assertEqual(g.username(), 'futballarc')  # cached, no extra call
        self.assertEqual(g.comments('M1'), [{'id': 'c1'}])
        self.assertEqual(g.reply('c1', 'hello'), 'r1')
        g.hide('c1')
        urls = [u for u, _ in calls]
        self.assertTrue(urls[3].endswith('/v23.0/M1/comments'))
        self.assertIn('graph.facebook.com', urls[3])
        self.assertTrue(urls[4].endswith('/c1/replies')); self.assertEqual(calls[4][1]['data']['message'], 'hello')
        self.assertTrue(urls[5].endswith('/c1')); self.assertEqual(calls[5][1]['data']['hide'], 'true')

    def test_permanent_error_and_no_token_in_error(self):
        g, _ = self.make([FakeResp(400, {'error': {'message': 'Unsupported', 'code': 100}})])
        with self.assertRaises(C.GraphError):
            g.reply('c1', 'x')
        g, _ = self.make([ConnectionError('https://graph.facebook.com/x?access_token=TOKEN123456')])
        with self.assertRaises(C.TransientError) as e:
            g.reply('c1', 'x')  # replies are never retried automatically
        self.assertNotIn('TOKEN', str(e.exception))


if __name__ == '__main__':
    unittest.main()


class TestAllMedia(Base):
    def test_caption_only_post_question_never_invents_facts(self):
        g = FakeGraph({'X1': [cm('Is he joining Chelsea?')]})
        g.extra_media = [{'id': 'X1', 'caption': 'Big news today\n\nSource: Sky Sports (latest report 1 Jan 2027)',
                          'timestamp': ts(5)}]
        s = self.go(g, posts=[])
        self.assertEqual(s['media_with_comments'], 1)
        self.assertEqual(len(g.replies), 1)
        msg = g.replies[0][1].lower()
        self.assertNotIn('official', msg); self.assertNotIn('confirmed', msg)

    def test_story_reel_question_is_not_answered_with_news_templates(self):
        g = FakeGraph({'S1': [cm('Is this real? When is part 2?')]})
        g.extra_media = [{'id': 'S1', 'caption': 'THE CLIQ ARC · EPISODE 12\nJasey makes his choice', 'timestamp': ts(3)}]
        self.go(g, posts=[])
        self.assertEqual(g.replies, [])

    def test_story_reel_praise_gets_a_light_reply(self):
        g = FakeGraph({'S2': [cm('This series is fire, love it 🔥')]})
        g.extra_media = [{'id': 'S2', 'caption': 'Big Match: the night it all changed', 'timestamp': ts(3)}]
        for seed in range(6):
            self.state.unlink(missing_ok=True)
            g.replies = []
            self.go(g, posts=[], seed=seed)
            if g.replies:
                break
        self.assertTrue(g.replies)

    def test_one_time_catchup_reaches_30_days_then_48h(self):
        old = cm('Is this confirmed?', hours_ago=24 * 20)
        g = FakeGraph({'M1': [old]})
        s = self.go(g, posts=[post(days_ago=25)], catchup=True)
        self.assertTrue(s['catchup']); self.assertEqual(len(g.replies), 1)
        self.assertTrue(self.saved().get('catchup_done') or json.loads(self.state.read_text())['catchup_done'])
        older = cm('Any update?', hours_ago=24 * 10)
        g2 = FakeGraph({'M1': [older]})
        s2 = self.go(g2, posts=[post(days_ago=25)])
        self.assertFalse(s2['catchup']); self.assertEqual(g2.replies, [])

    def test_media_without_comments_not_fetched(self):
        class Count(FakeGraph):
            calls = 0
            def comments(self, mid):
                Count.calls += 1
                return super().comments(mid)
        g = Count({})
        g.extra_media = [{'id': 'E1', 'caption': 'x', 'timestamp': ts(2)}]
        self.go(g, posts=[])
        self.assertEqual(Count.calls, 0)
