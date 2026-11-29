# radioko for Linux: the rules without GTK (python3 -m unittest discover -s tests, or `meson test`).
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'src'))

from radioko import rules, search  # noqa: E402

RELAY_URL = 'https://relay.example/s/abcdefgh12.' + 'A' * 43


class Search(unittest.TestCase):
    def test_same_hits_as_the_site(self):
        with open(os.path.join(HERE, 'fixtures', 'search.json'), encoding='utf-8') as f:
            fx = json.load(f)
        n = 0
        for p, ed in fx['editions'].items():
            for case in ed['cases']:
                got = [s['slug'] for s in search.search(ed['stations'], case['q'], 30)]
                self.assertEqual(got, case['hits'], f'{p}: "{case["q"]}"')
                n += 1
        self.assertGreater(n, 50)

    def test_fold(self):
        self.assertEqual(search.fold('Łódź'), 'lodz')
        self.assertEqual(search.fold('Fußball'), 'fussball')
        self.assertEqual(search.fold('ΡΥΘΜΟΣ'), 'ρυθμοσ')


class Streams(unittest.TestCase):
    def test_https_only_each_once(self):
        st = {'stream': 'https://a.example/live', 'hls': 0, 'f': 'mp3',
              'alts': [{'stream': 'http://b.example/live'}, {'stream': 'https://a.example/live'}, {'stream': 'https://c.example/x.m3u8', 'hls': 1}]}
        c = rules.candidates(st)
        self.assertEqual([x['stream'] for x in c], ['https://a.example/live', 'https://c.example/x.m3u8'])
        self.assertTrue(c[1]['hls'])

    def test_relay_fallback_only_when_signed(self):
        c = rules.candidates({'stream': 'https://a.example:8443/live', 'fb': RELAY_URL})
        self.assertEqual(c[0]['fb'], RELAY_URL)
        self.assertTrue(rules.other_port(c[0]))
        c = rules.candidates({'stream': 'https://a.example:8443/live', 'fb': 'https://elsewhere.example/x'})
        self.assertNotIn('fb', c[0])
        self.assertFalse(rules.other_port({'stream': 'https://a.example/live'}))

    def test_clean_station(self):
        ok = rules.clean_station({'slug': 'de/swr3', 'name': ' SWR3 ', 'stream': 'https://x.example/s', 'uuid': 'a' * 8 + '-' + 'b' * 27,
                                  'logo': '/logos/0123456789abcdef0123.webp', 'geo': 'DE', 'm': 'Pop', 'also': '96.8'})
        self.assertEqual(ok['name'], 'SWR3')
        self.assertEqual(ok['logo'], '/logos/0123456789abcdef0123.webp')
        self.assertEqual(ok['geo'], 'DE')
        self.assertIsNone(rules.clean_station({'slug': 'de/swr3', 'name': 'x', 'stream': 'http://x.example/s'}))
        self.assertIsNone(rules.clean_station({'slug': 'DE/swr3', 'name': 'x', 'stream': 'https://x.example/s'}))
        self.assertIsNotNone(rules.clean_station({'slug': 'gr/ράδιο-1', 'name': 'x', 'stream': 'https://x.example/s'}))
        self.assertIsNone(rules.clean_station({'slug': 'tr/x', 'name': 'x', 'stream': 'https://x.example/s'}))
        bad_logo = rules.clean_station({'slug': 'de/a', 'name': 'x', 'stream': 'https://x.example/s', 'logo': 'https://evil.example/l.png'})
        self.assertEqual(bad_logo['logo'], '')

    def test_no_play_reported(self):
        # owner, 29 Nov 2026: no play is reported to Radio Browser (or anyone); nothing in the app names its counter
        self.assertFalse(hasattr(rules, 'RB_CLICK') or hasattr(rules, 'counts_at_radio_browser'))
        src = os.path.dirname(os.path.abspath(rules.__file__))
        for f in sorted(os.listdir(src)):
            if f.endswith('.py') and f != 'selftest.py':  # (the self-test names it to check that nothing goes there)
                with open(os.path.join(src, f), encoding='utf-8') as fh:
                    self.assertNotIn('radio-browser.info', fh.read(), f)

    def test_page_url(self):
        self.assertEqual(rules.page_url('us/kexp'), 'https://radioko.com/us/kexp/')
        self.assertEqual(rules.page_url('gr/ράδιο'), 'https://radioko.com/gr/%CF%81%CE%AC%CE%B4%CE%B9%CE%BF/')

    def test_remember(self):
        a, b = {'slug': 'us/a'}, {'slug': 'us/b'}
        self.assertEqual(rules.remember([a, b], b, 30), [b, a])
        self.assertEqual(len(rules.remember([{'slug': f'us/{i}'} for i in range(40)], a, 30)), 30)


class Languages(unittest.TestCase):
    EDITIONS = [{'p': 'us', 'cc': 'US'}, {'p': 'de', 'cc': 'DE'}, {'p': 'at', 'cc': 'AT'}, {'p': 'br', 'cc': 'BR'}, {'p': 'tr', 'cc': 'TR'}]

    def test_default_edition(self):
        self.assertEqual(rules.default_edition(self.EDITIONS, ['de_AT.UTF-8', 'de_AT', 'de', 'C']), 'at')
        self.assertEqual(rules.default_edition(self.EDITIONS, ['de']), 'de')
        self.assertEqual(rules.default_edition(self.EDITIONS, ['pt']), 'br')
        self.assertEqual(rules.default_edition(self.EDITIONS, ['tr_TR.UTF-8', 'tr']), 'us')
        self.assertEqual(rules.default_edition(self.EDITIONS, ['C']), 'us')

    def test_ui_language(self):
        langs = ['en', 'de', 'zh', 'zh-Hant', 'nb', 'he', 'sr']
        self.assertEqual(rules.ui_language(['zh_TW.UTF-8'], langs), 'zh-Hant')
        self.assertEqual(rules.ui_language(['zh_CN.UTF-8'], langs), 'zh')
        self.assertEqual(rules.ui_language(['nn_NO'], langs), 'nb')
        self.assertEqual(rules.ui_language(['iw_IL'], langs), 'he')
        self.assertEqual(rules.ui_language(['sr_RS@latin'], langs), 'sr')
        self.assertEqual(rules.ui_language(['fr_FR', 'de_DE'], langs), 'de')
        self.assertEqual(rules.ui_language(['C', 'POSIX'], langs), 'en')

    def test_keyboard_dashes(self):
        self.assertEqual(rules.keyboard_dashes('A \u2014 B \u2013 C'), 'A - B - C')


class Words(unittest.TestCase):
    def test_every_language_has_every_word(self):
        d = os.path.join(HERE, '..', 'data', 'i18n')
        with open(os.path.join(d, 'en.json'), encoding='utf-8') as f:
            keys = set(json.load(f))
        for name in os.listdir(d):
            with open(os.path.join(d, name), encoding='utf-8') as f:
                words = json.load(f)
            self.assertEqual(set(words), keys, name)
            for k, v in words.items():
                self.assertNotRegex(v, '[\u2013\u2014]', f'{name} {k}')


if __name__ == '__main__':
    unittest.main()
