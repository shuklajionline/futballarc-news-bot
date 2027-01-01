"""Data-backed replies to factual claims. The model call is faked; these tests check the
pipeline: the claim is detected, real stats are passed in, numbers must be backed by
evidence, and the verdict decides the reply. Nothing calls the real Claude or FPL APIs."""
import json, random, shutil, sys, tempfile, unittest
from datetime import timedelta
from pathlib import Path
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


RIGHT = {'claim': 'Ngumoha is getting minutes', 'verdict': 'right',
         'reply': "Fair shout \U0001f605 441 PL mins so far, but only 4 starts, and that's Plettenberg's point. Enough to keep Bayern away?",
         'evidence_used': [{'fact': '441 Premier League minutes, 4 starts', 'source': 'official FPL data'}]}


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


class TestGuard(unittest.TestCase):
    def test_numbers_backed(self):
        ev = 'Rio Ngumoha: 441 Premier League minutes, 4 starts [FPL]'
        self.assertTrue(F.numbers_backed('441 mins and 4 starts', ev))
        self.assertFalse(F.numbers_backed('900 mins', ev))
        self.assertTrue(F.numbers_backed('on a 2 year deal? 441 mins', ev, comment='sign him on a 2 year contract'))

    def test_main_run_never_calls_paid_ai(self):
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
        s, g, c = self.go(lambda *a, **k: RIGHT)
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
