"""AI comment replies on recorded data (no network, no model download).
The model is faked; the tests check the evidence building, the prompt, the guards and
the posting flow. The real Qwen3-4B output is checked in the comments-ai workflow."""
import json, re, shutil, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ai_reply as A  # noqa: E402

NGUMOHA_COMMENT = 'Rio IS getting minutes what are you talking about ?'
NGUMOHA_CAPTION = ('Rio Ngumoha transfer rumour: Bayern watching\n\nBayern think Ngumoha wants more starts.\n\n'
                   'Source: Florian Plettenberg (latest report 30 Dec 2026)')
NGUMOHA_STATS = [{'player': 'Rio Ngumoha', 'club': 'Liverpool', 'pl_minutes': 445, 'pl_starts': 4, 'pl_goals': 1,
                  'pl_assists': 2, 'source': 'official FPL data (fantasy.premierleague.com)'}]
NGUMOHA_NEWS = ['Ngumoha off the bench at half-time as Liverpool win 5-2 at Villa (Liverpool FC, 30 Dec) [news headline]']

RUDIGER_COMMENT = ('Madrid should let him walk and use buy back clause for Como CB. United should sign him with '
                   '2 year contract to replace Maguire experience from backline')
RUDIGER_CAPTION = ('Antonio Rudiger transfer news: Man Utd ask about him\n\n'
                   'Source: The Athletic, Fabrizio Romano (latest report 31 Dec 2026)')
RUDIGER_NEWS = [
    'Real Madrid plan to use 9m euro Jacobo Ramon buy-back clause in summer 2027 (Goal, 29 Dec) [news headline]',
    'Rudiger contract extended by one year until June 2027 (realmadrid.com, 16 Jun 2026) [news headline]',
    'Rudiger turns 34 on 3 March 2027 [Wikidata]',
    'Man Utd asked about Rudiger but Madrid block January exit (The Athletic, 31 Dec) [news headline]',
    'Maguire signs new Man Utd deal to June 2027 with option of a further year (ESPN, Apr 2026) [news headline]']


class FakeLLM:
    def __init__(self, answer):
        self.answer, self.prompts, self.stats = answer, [], {'calls': 0}

    def __call__(self, prompt):
        self.prompts.append(prompt); self.stats['calls'] += 1
        return self.answer if isinstance(self.answer, str) else json.dumps(self.answer)

    def stop(self):
        pass


class TestEvidence(unittest.TestCase):
    def test_numbers_only_from_code(self):
        facts = A.gather_evidence(NGUMOHA_COMMENT, NGUMOHA_CAPTION, 'Rio Ngumoha', stats=NGUMOHA_STATS, news=NGUMOHA_NEWS)
        joined = '\n'.join(facts)
        self.assertIn('445 Premier League minutes, 4 starts', joined)
        self.assertIn('Plettenberg', joined)
        self.assertIn('5-2 at Villa', joined)

    def test_names_in_comment(self):
        n = A.names_in(RUDIGER_COMMENT)
        self.assertIn('Como', n); self.assertIn('Maguire', n)
        self.assertNotIn('Madrid', n)  # too generic on its own


class TestJudge(unittest.TestCase):
    def facts(self, which):
        if which == 'ngumoha':
            return A.gather_evidence(NGUMOHA_COMMENT, NGUMOHA_CAPTION, 'Rio Ngumoha', stats=NGUMOHA_STATS, news=NGUMOHA_NEWS)
        return A.gather_evidence(RUDIGER_COMMENT, RUDIGER_CAPTION, 'Antonio Rudiger', stats=[], news=RUDIGER_NEWS)

    def test_ngumoha_commenter_right_with_minutes(self):
        llm = FakeLLM({'verdict': 'right', 'reply': "Fair shout 😅 445 PL minutes so far, but only 4 starts, and starts were Plettenberg's point. Enough to keep Bayern away?"})
        out = A.judge(NGUMOHA_COMMENT, self.facts('ngumoha'), llm, stats=NGUMOHA_STATS)
        self.assertEqual(out['verdict'], 'right')
        self.assertIn('445', out['reply']); self.assertIn('4 starts', out['reply'])
        self.assertIn('445 Premier League minutes', llm.prompts[0])   # the data reached the model
        self.assertIn('/no_think', llm.prompts[0])

    def test_rudiger_opinion_each_fact_checked(self):
        llm = FakeLLM({'verdict': 'opinion', 'reply': 'Proper director-of-football stuff 🧠 Reports say Madrid plan the 9m Ramon buy-back in summer 2027, and Maguire runs to June 2027 too. Rudiger at 34 on 2 years?'})
        out = A.judge(RUDIGER_COMMENT, self.facts('rudiger'), llm)
        self.assertEqual(out['verdict'], 'opinion')
        for n in ('9', '2027', '34'):
            self.assertIn(n, out['reply'])

    def test_wrong_claim(self):
        llm = FakeLLM({'verdict': 'wrong', 'reply': 'Not quite 😄 he has 4 PL starts this season, mostly off the bench.'})
        out = A.judge('Rio has started every game', self.facts('ngumoha'), llm)
        self.assertEqual(out['verdict'], 'wrong')

    def test_invented_number_is_dropped(self):
        llm = FakeLLM({'verdict': 'opinion', 'reply': 'Madrid would pay 12m for Ramon, easy 😂'})
        self.assertIsNone(A.judge(RUDIGER_COMMENT, self.facts('rudiger'), llm))

    def test_verdict_without_any_number_is_dropped(self):
        llm = FakeLLM({'verdict': 'right', 'reply': 'You are right, he plays loads!'})
        self.assertIsNone(A.judge(NGUMOHA_COMMENT, self.facts('ngumoha'), llm))

    def test_unknown_or_garbage_gives_nothing(self):
        for ans in ({'verdict': 'unknown', 'reply': ''}, 'not json at all', '<think>x</think>{"verdict": "right"}'):
            self.assertIsNone(A.judge(NGUMOHA_COMMENT, self.facts('ngumoha'), FakeLLM(ans)))

    def test_links_and_mentions_dropped(self):
        llm = FakeLLM({'verdict': 'right', 'reply': '445 mins, check https://x.com @someone'})
        self.assertIsNone(A.judge(NGUMOHA_COMMENT, self.facts('ngumoha'), llm))

    def test_no_facts_no_model_call(self):
        llm = FakeLLM({'verdict': 'right', 'reply': 'x'})
        self.assertIsNone(A.judge(NGUMOHA_COMMENT, [], llm)); self.assertEqual(llm.prompts, [])


class FakeIG:
    def __init__(self, texts, caption):
        self.texts, self.cap, self.replies = texts, caption, []

    def comment(self, cid):
        return {'id': cid, 'text': self.texts[cid]}

    def caption(self, mid):
        return self.cap

    def reply(self, cid, msg):
        self.replies.append((cid, msg)); return 'r' + cid


class TestRun(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.patches = [mock.patch.object(A, 'AI_F', self.dir / 'ai.json'),
                        mock.patch.object(A, 'COMMENTS_F', self.dir / 'c.json'),
                        mock.patch.object(A.common, 'log_event'),
                        mock.patch.object(A.common, 'kill_switch', return_value=None)]
        for p in self.patches:
            p.start()
        (self.dir / 'c.json').write_text(json.dumps({'comments': [
            {'comment_id': 'N1', 'media_id': 'M1', 'flagged': True, 'flag_reason': 'needs a fact check', 'reply': None},
            {'comment_id': 'P1', 'media_id': 'M1', 'flagged': False, 'reply': 'thanks!'}]}), encoding='utf-8')

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def ev(self, text, caption, player, stats=None):
        return A.gather_evidence(text, caption, player, stats=NGUMOHA_STATS, news=NGUMOHA_NEWS)

    def test_flagged_claim_gets_data_backed_reply_once(self):
        ig = FakeIG({'N1': NGUMOHA_COMMENT}, NGUMOHA_CAPTION)
        llm = FakeLLM({'verdict': 'right', 'reply': 'Fair shout 😅 445 PL mins, but only 4 starts. Bayern watching?'})
        s = A.run({}, ig=ig, llm=llm, evidence_fn=self.ev, bot_posts=[], stats_fn=lambda *a: NGUMOHA_STATS)
        self.assertEqual(s['replied'], 1); self.assertEqual(ig.replies[0][0], 'N1')
        s2 = A.run({}, ig=ig, llm=llm, evidence_fn=self.ev, bot_posts=[], stats_fn=lambda *a: NGUMOHA_STATS)   # never twice
        self.assertEqual((s2['pending'], len(ig.replies)), (0, 1))
        saved = json.loads((self.dir / 'ai.json').read_text(encoding='utf-8'))
        self.assertNotIn('username', json.dumps(saved))

    def test_dry_run_posts_nothing(self):
        ig = FakeIG({'N1': NGUMOHA_COMMENT}, NGUMOHA_CAPTION)
        s = A.run({}, dry=True, ig=ig, llm=FakeLLM({'verdict': 'right', 'reply': '445 mins, 4 starts 😅'}),
                  evidence_fn=self.ev, bot_posts=[], stats_fn=lambda *a: NGUMOHA_STATS)
        self.assertEqual(ig.replies, []); self.assertEqual(len(s['replies']), 1)

    def test_force_follow_up_on_an_answered_comment(self):
        ig = FakeIG({'P1': NGUMOHA_COMMENT, 'N1': NGUMOHA_COMMENT}, NGUMOHA_CAPTION)
        llm = FakeLLM({'verdict': 'right', 'reply': 'Fair shout 😅 445 PL mins, only 4 starts though.'})
        A.run({}, force=('P1',), ig=ig, llm=llm, evidence_fn=self.ev, bot_posts=[], stats_fn=lambda *a: NGUMOHA_STATS)
        self.assertIn('P1', [c for c, _ in ig.replies])

    def test_rejected_reply_is_not_posted(self):
        ig = FakeIG({'N1': NGUMOHA_COMMENT}, NGUMOHA_CAPTION)
        s = A.run({}, ig=ig, llm=FakeLLM({'verdict': 'right', 'reply': 'He has 900 minutes 😂'}),
                  evidence_fn=self.ev, bot_posts=[], stats_fn=lambda *a: NGUMOHA_STATS)
        self.assertEqual(ig.replies, []); self.assertEqual(s['dropped'], 1)


if __name__ == '__main__':
    unittest.main()


class TestCodeDecides(unittest.TestCase):
    def facts(self):
        return A.gather_evidence(NGUMOHA_COMMENT, NGUMOHA_CAPTION, 'Rio Ngumoha', stats=NGUMOHA_STATS, news=NGUMOHA_NEWS)

    def test_stat_verdicts(self):
        self.assertEqual(A.stat_verdict(NGUMOHA_COMMENT, NGUMOHA_STATS)[0], 'right')
        self.assertEqual(A.stat_verdict('Rio never plays, always on the bench', NGUMOHA_STATS)[0], 'wrong')
        self.assertEqual(A.stat_verdict('Rio starts every game', NGUMOHA_STATS)[0], 'wrong')
        self.assertIsNone(A.stat_verdict('Rio should join Bayern', NGUMOHA_STATS))

    def test_the_real_bad_answer_from_github_is_blocked(self):
        # Qwen's real dry-run answer on 1 Jan: wrong verdict and "Fact 1" wording
        bad = {'verdict': 'wrong', 'reply': "You're wrong. Rio Ngumoha is with Liverpool, not Bayern. Fact 1 shows he's playing for Liverpool this season. \U0001f605"}
        self.assertIsNone(A.judge(NGUMOHA_COMMENT, self.facts(), FakeLLM(bad), stats=NGUMOHA_STATS))

    def test_code_verdict_overrides_model(self):
        ans = {'verdict': 'wrong', 'reply': 'Fair shout \U0001f605 445 PL mins so far, just 4 starts though.'}
        out = A.judge(NGUMOHA_COMMENT, self.facts(), FakeLLM(ans), stats=NGUMOHA_STATS)
        self.assertEqual(out['verdict'], 'right')

    def test_model_must_agree_with_itself_when_code_cannot_decide(self):
        answers = iter([json.dumps({'verdict': 'opinion', 'reply': 'Reports say 9m buy-back in 2027 \U0001f9e0'}),
                        json.dumps({'verdict': 'wrong', 'reply': 'Nope, 9m in 2027'})])
        class Flaky(FakeLLM):
            def __call__(self, prompt):
                return next(answers)
        facts = A.gather_evidence(RUDIGER_COMMENT, RUDIGER_CAPTION, 'Antonio Rudiger', stats=[], news=RUDIGER_NEWS)
        self.assertIsNone(A.judge(RUDIGER_COMMENT, facts, Flaky(None)))


class TestSecondRealRun(unittest.TestCase):
    def test_right_verdict_with_undercutting_words_is_blocked(self):
        facts = A.gather_evidence(NGUMOHA_COMMENT, NGUMOHA_CAPTION, 'Rio Ngumoha', stats=NGUMOHA_STATS, news=NGUMOHA_NEWS)
        bad = {'verdict': 'right', 'reply': "He's played 445 PL minutes this season, but only 4 starts. Maybe you meant someone else? \U0001f605"}
        self.assertIsNone(A.judge(NGUMOHA_COMMENT, facts, FakeLLM(bad), stats=NGUMOHA_STATS))

    def test_news_queries_use_full_names_only(self):
        seen = []
        with mock.patch.object(A, '_gn', side_effect=lambda q, n=5: seen.append(q) or [f'{q} story']):
            A.gather_evidence(NGUMOHA_COMMENT, NGUMOHA_CAPTION, None, stats=NGUMOHA_STATS)
        self.assertIn('Rio Ngumoha', seen)
        self.assertNotIn('Rio', seen)


class TestLiveRunReply(unittest.TestCase):
    def test_trailing_our_post_said_is_blocked(self):
        facts = A.gather_evidence(NGUMOHA_COMMENT, NGUMOHA_CAPTION, 'Rio Ngumoha', stats=NGUMOHA_STATS, news=NGUMOHA_NEWS)
        bad = {'verdict': 'right', 'reply': 'Right on \U0001f605 445 PL minutes, but only 4 starts. Our post said Bayern lost at home to Slavia...'}
        self.assertIsNone(A.judge(NGUMOHA_COMMENT, facts, FakeLLM(bad), stats=NGUMOHA_STATS))
