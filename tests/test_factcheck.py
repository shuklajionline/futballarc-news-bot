"""Data-backed replies to factual claims. The model call is faked; these tests check the
pipeline: the claim is detected, real stats are passed in, numbers must be backed by
evidence, and the verdict decides the reply. Nothing calls the real Claude or FPL APIs."""
import json, random, shutil, sys, tempfile, unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import comments as C  # noqa: E402
import factcheck as F  # noqa: E402
from tests.test_comments import NOW, FakeGraph, cm  # noqa: E402

RIO_CAPTION = ("Rio Ngumoha transfer rumour: Bayern watching \U0001f440\n\nBayern think Ngumoha wants more starts.\n\n"
               "Source: Florian Plettenberg (latest report 30 Dec 2026)")
FPL = [{'id': 1, 'first_name': 'Rio', 'second_name': 'Ngumoha', 'web_name': 'Ngumoha', 'team': 12,
        'minutes': 441, 'starts': 4, 'goals_scored': 1, 'assists': 2},
       {'id': 2, 'first_name': 'Mohamed', 'second_name': 'Salah', 'web_name': 'M.Salah', 'team': 12,
        'minutes': 1500, 'starts': 17, 'goals_scored': 12, 'assists': 8}]
TEAMS = {'12': 'Liverpool'}


class FakeClaude:
    """Returns a fixed structured answer; records what it was sent."""
    def __init__(self, answer):
        self.answer, self.sent = answer, []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kw):
        self.sent.append(kw)
        return SimpleNamespace(stop_reason='end_turn',
                               content=[SimpleNamespace(type='text', text=json.dumps(self.answer))])


RIGHT = {'claim': 'Ngumoha is getting minutes', 'verdict': 'right',
         'reply': "Fair shout \U0001f605 441 PL mins so far, but only 4 starts, and that's Plettenberg's point. Enough to keep Bayern away?",
         'evidence_used': [{'fact': '441 Premier League minutes, 4 starts', 'source': 'official FPL data'}]}
WRONG = {'claim': 'Salah has 20 league goals', 'verdict': 'wrong',
         'reply': 'Close but not quite \U0001f604 Salah is on 12 PL goals this season, still flying though.',
         'evidence_used': [{'fact': 'Salah 12 Premier League goals', 'source': 'official FPL data'}]}
PARTLY = {'claim': 'Ngumoha has started loads and scored 5', 'verdict': 'partly',
          'reply': 'Half right! He is playing (441 mins) but only 4 starts and 1 PL goal so far \u26bd',
          'evidence_used': [{'fact': '441 minutes, 4 starts, 1 goal', 'source': 'official FPL data'}]}


class TestDetectAndStats(unittest.TestCase):
    def test_claims_detected(self):
        for t in ('Rio IS getting minutes what are you talking about ?', 'he already signed last week',
                  'Salah has 20 goals this season', 'that fee is wrong', 'this is fake'):
            self.assertTrue(F.is_factual_claim(t), t)
        for t in ('what a player \U0001f525', 'love this page', 'lol'):
            self.assertFalse(F.is_factual_claim(t), t)
        self.assertEqual(C.classify('Rio IS getting minutes what are you talking about ?')[2], 'claim')

    def test_fpl_stats_found_by_name(self):
        s = F.fpl_stats(['Rio IS getting minutes', RIO_CAPTION], elements=FPL, teams=TEAMS)
        self.assertEqual(s[0]['player'], 'Rio Ngumoha')
        self.assertEqual((s[0]['pl_minutes'], s[0]['pl_starts']), (441, 4))
        self.assertIn('FPL', s[0]['source'])


class TestVerdicts(unittest.TestCase):
    def run_check(self, answer, comment):
        fake = FakeClaude(answer)
        stats = F.fpl_stats([comment, RIO_CAPTION], elements=FPL, teams=TEAMS)
        out = F.check_claim(comment, {'caption': RIO_CAPTION, 'caption_only': True}, 'en', 'friendly',
                            {'caption': {'model': 'claude-opus-5-6'}}, stats=stats, client=fake)
        return out, fake

    def test_ngumoha_commenter_right_with_numbers(self):
        out, fake = self.run_check(RIGHT, 'Rio IS getting minutes what are you talking about ?')
        self.assertEqual(out['verdict'], 'right')
        self.assertIn('441', out['reply']); self.assertIn('4 starts', out['reply'])
        sent = json.loads(fake.sent[0]['messages'][0]['content'])
        self.assertEqual(sent['stats'][0]['pl_minutes'], 441)          # real data went to the model
        self.assertEqual(fake.sent[0]['model'], 'claude-opus-5-6')
        self.assertEqual(fake.sent[0]['tools'][0]['type'], 'web_search_20260318')

    def test_wrong_claim_corrected_with_number(self):
        out, _ = self.run_check(WRONG, 'Salah has 20 league goals this season')
        self.assertEqual(out['verdict'], 'wrong'); self.assertIn('12', out['reply'])

    def test_partly_right(self):
        out, _ = self.run_check(PARTLY, 'Rio has started loads and scored 5')
        self.assertEqual(out['verdict'], 'partly'); self.assertIn('4 starts', out['reply'])

    def test_invented_number_is_rejected(self):
        bad = {**RIGHT, 'reply': 'He has 900 minutes already \U0001f602'}
        out, _ = self.run_check(bad, 'Rio IS getting minutes')
        self.assertIsNone(out)

    def test_unknown_verdict_gives_nothing(self):
        out, _ = self.run_check({'claim': 'x', 'verdict': 'unknown', 'reply': '', 'evidence_used': []}, 'Rio got 3 red cards')
        self.assertIsNone(out)

    def test_no_key_no_client_returns_none(self):
        with mock.patch.object(F.common, 'secret', return_value=''):
            self.assertIsNone(F.check_claim('Rio IS getting minutes', {}, 'en', 'friendly', {}))


class TestReplierUsesData(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp()); self.state = self.dir / 'c.json'; self.posts = self.dir / 'p.json'
        self.state.write_text(json.dumps({'version': 1, 'comments': [], 'recent_templates': [],
                                          'catchup_done': NOW.isoformat()}), encoding='utf-8')
        self.posts.write_text('[]', encoding='utf-8')
        self.p = [mock.patch.object(C.common, 'log_event'), mock.patch.object(C.common, 'kill_switch', return_value=None)]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def go(self, factcheck):
        c = cm('Rio IS getting minutes what are you talking about ?')
        g = FakeGraph({'R1': [c]})
        g.posts = []
        g.extra_media = [{'id': 'R1', 'caption': RIO_CAPTION,
                          'timestamp': (NOW - timedelta(days=1)).strftime('%Y-%m-%dT%H:%M:%S+0000')}]
        s = C.run({'caption': {}}, {'comments': {}}, client=g, sleep=lambda x: None, rng=random.Random(1),
                  clock=lambda: NOW, claude=lambda *a, **k: None, state_path=self.state, posts_path=self.posts,
                  factcheck=factcheck)
        return s, g, c

    def test_ngumoha_reply_is_the_data_backed_one(self):
        s, g, c = self.go(lambda *a, **k: F.validate(RIGHT))
        self.assertEqual(len(g.replies), 1)
        self.assertIn('441', g.replies[0][1])
        self.assertNotIn("hasn't been reported", g.replies[0][1])

    def test_ngumoha_without_data_is_flagged_never_generic(self):
        s, g, c = self.go(lambda *a, **k: None)
        self.assertEqual(g.replies, [])
        rec = json.loads(self.state.read_text(encoding='utf-8'))['comments'][0]
        self.assertEqual((rec['flagged'], rec['flag_reason']), (True, 'needs a fact check'))


if __name__ == '__main__':
    unittest.main()
