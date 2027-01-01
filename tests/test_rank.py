"""Label safety: a wrong FAKE or OFFICIAL is the worst mistake the bot can make."""
import sys, unittest
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import rank  # noqa: E402
from common import now  # noqa: E402

CFG = {'min_reliable_outlets': 2, 'repeat_player_cooldown_hours': 72}
LUKAKU = {'qid': 'Q313316', 'name': 'Romelu Lukaku', 'sitelinks': 80, 'clubs_now': ['Fenerbahçe S.K.'],
          'nat_qids': [], 'footballer': True}


def item(outlet, key, title, hours_ago, lang='en'):
    return {'source_key': key, 'source': outlet, 'outlet': outlet, 'tier': 1, 'lang': lang, 'title': title,
            'summary': 'transfer', 'link': 'https://x', 'published': (now() - timedelta(hours=hours_ago)).isoformat(),
            'player': LUKAKU}


class TestFakeLabel(unittest.TestCase):
    def test_denial_about_another_club_is_not_fake(self):
        items = [item('Fabrizio Romano (via TEAMtalk)', 'romano',
                      'Romano drops bombshell on Man Utd signing Lukaku after transfer greenlit', 3),
                 item('Marca', 'marca', 'El agente de Lukaku desmiente que haya un acuerdo con el Celta', 5, 'es')]
        s = rank.build_stories(items, CFG, {})
        self.assertTrue(s)
        st = s[0]
        self.assertFalse(st['status'] == 'FAKE' and st['dest'] == 'Manchester United',
                         f"wrong label: {st['status']} -> {st['dest']}")

    def test_denial_of_the_same_move_is_fake(self):
        items = [item('Sky Sports', 'sky', 'Lukaku linked with Manchester United return', 8),
                 item('BBC Sport', 'bbc', "Lukaku's agent denies Manchester United talks", 2)]
        st = rank.build_stories(items, CFG, {})[0]
        self.assertEqual((st['status'], st['dest']), ('FAKE', 'Manchester United'))

    def test_newer_report_that_the_move_is_on_beats_the_denial(self):
        items = [item('BBC Sport', 'bbc', "Lukaku's agent denies Manchester United talks", 6),
                 item('Sky Sports', 'sky', 'Manchester United in talks to sign Lukaku', 1)]
        st = rank.build_stories(items, CFG, {})[0]
        self.assertNotEqual(st['status'], 'FAKE')


if __name__ == '__main__':
    unittest.main()
