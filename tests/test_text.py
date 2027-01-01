"""Captions and image text must never carry mojibake (double-decoded UTF-8)."""
import json, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import common  # noqa: E402
import compose  # noqa: E402

GOOD = 'It\u2019s been shot down \u274c \u2705 \u23f3 Fern\u00e1ndez J\u00fanior'


class TestMojibake(unittest.TestCase):
    def test_detects_typical_mojibake(self):
        bad = GOOD.encode('utf-8').decode('cp1252', errors='replace')
        self.assertTrue(common.has_mojibake(bad))
        for s in ['It\u00e2\u20ac\u2122s', '\u00c3\u00a9', 'x\udc9d', '\ufffd']:
            self.assertTrue(common.has_mojibake(s), ascii(s))

    def test_good_text_untouched(self):
        self.assertFalse(common.has_mojibake(GOOD))
        self.assertEqual(common.fix_mojibake(GOOD), GOOD)

    def test_repairs_double_decoding(self):
        bad = 'It\u2019s been shot down'.encode('utf-8').decode('cp1252')
        self.assertEqual(common.fix_mojibake(bad), 'It\u2019s been shot down')

    def test_unrepairable_returns_none(self):
        self.assertIsNone(common.fix_mojibake('broken \udc9d text'))

    def test_template_captions_are_clean(self):
        for st in ('OFFICIAL', 'DEAL NOT DONE', 'RUMOUR', 'FAKE'):
            story = {'player': {'name': 'V\u00edtor Rom\u00e1n'}, 'status': st, 'dest': 'Atl\u00e9tico Madrid',
                     'from_club': 'Sporting CP', 'renewal': False, 'sources': [], 'evidence': []}
            first, q, send = compose.template_caption(story)
            for t in (first, q, send, compose.plain_line(story)):
                self.assertFalse(common.has_mojibake(t), ascii(t))

    def test_queued_and_published_captions_are_clean(self):
        for f in ('state/queue.json', 'state/posts.json'):
            p = ROOT / f
            if not p.exists():
                continue
            data = json.loads(p.read_text(encoding='utf-8'))
            items = data.values() if isinstance(data, dict) else data
            for it in items:
                self.assertFalse(common.has_mojibake(it.get('caption', '')), f'{f}: {it.get("id")}')


if __name__ == '__main__':
    unittest.main()
