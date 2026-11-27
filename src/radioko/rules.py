# radioko for Linux: the rules every radioko app follows (the browser extension's extension/lib.js and the TV app), here
# without GTK so the tests can run them anywhere. The station lists are radioko.com's own JSON (/ext/editions.json and
# /ext/<edition>.json); a station's streams are HTTPS only, an http stream reaches the app only as the relay's signed
# https address radioko's build wrote in its place; a play is counted at Radio Browser as its terms ask.
import os
import re
import unicodedata
from urllib.parse import quote, urlsplit

ORIGIN = os.environ.get('RADIOKO_ORIGIN', 'https://radioko.com').rstrip('/')
# Radio Browser's terms ask directories to count a play: the only request to anyone but radioko and the stations
RB_CLICK = os.environ.get('RADIOKO_RB_CLICK', 'https://all.api.radio-browser.info/json/url/')
# tests only: a local stand-in for radioko.com on the loopback address may hand out plain-http streams
LOOPBACK_TEST = ORIGIN.startswith('http://127.0.0.1:')
RELAY = re.compile(r'/s/[A-Za-z0-9_-]{8,4000}\.[A-Za-z0-9_-]{43}$')
LOGO = re.compile(r'^/logos/[0-9a-f]{20}\.webp$')
UUID = re.compile(r'^[0-9a-f-]{36}$')
MAX_FAV = 200
MAX_RECENT = 30
# radioko never lists a station from Turkey, and no edition is picked for it
NO_EDITION = {'TR'}


def _scheme_ok(u):
    try:
        p = urlsplit(u)
    except ValueError:
        return False
    if p.scheme == 'https' and p.hostname:
        return True
    return LOOPBACK_TEST and p.scheme == 'http' and p.hostname == '127.0.0.1'


def relayed(u):
    return isinstance(u, str) and u.startswith('https://') and RELAY.search(u) is not None


def candidates(st):
    """A station's streams in the order they are tried: its own, then its other qualities (alts), each address once,
    HTTPS only. `fb`: the relay's copy of a stream on a port other than 443."""
    seen = set()
    out = []
    alts = st.get('alts') if isinstance(st, dict) and isinstance(st.get('alts'), list) else []
    for c in [st, *alts]:
        if not isinstance(c, dict) or not isinstance(c.get('stream'), str) or not _scheme_ok(c['stream']) or c['stream'] in seen:
            continue
        seen.add(c['stream'])
        x = {'stream': c['stream'], 'hls': bool(c.get('hls'))}
        if isinstance(c.get('f'), str):
            x['f'] = c['f']
        if relayed(c.get('fb')):
            x['fb'] = c['fb']
        out.append(x)
    return out


def other_port(c):
    """A direct https stream on a port other than 443: networks that let only 80 and 443 out drop it, the relay reaches it."""
    if c.get('hls') or relayed(c.get('stream')):
        return False
    try:
        p = urlsplit(c['stream'])
        return p.scheme == 'https' and p.port is not None
    except ValueError:
        return False


def page_url(slug):
    """A station's page on radioko.com (the app's one outbound link), percent-encoded as the site writes its links."""
    return f"{ORIGIN}/{quote(slug, safe=';,/?:@&=+$-_.!~*()#' + chr(39))}/"


def logo_url(logo):
    """Only logos radioko hosts; anything else shows the station's initials."""
    return f'{ORIGIN}{logo}' if isinstance(logo, str) and LOGO.match(logo) else ''


def initials(name):
    """Two letters for a station without a logo: the first of its first two words, letters and digits only."""
    kept = ''.join(ch for ch in (name or '?') if ch == ' ' or unicodedata.category(ch)[0] in 'LN')
    return ''.join(w[0] for w in kept.split()[:2]) or '?'


def _slug_ok(s):
    if not isinstance(s, str) or len(s) < 4 or not re.match(r'^[a-z]{2}/', s):
        return False
    rest = s[3:]
    if not 1 <= len(rest) <= 120:
        return False
    return all(ch == '-' or unicodedata.category(ch)[0] in 'LMN' for ch in rest)


def clean_station(x):
    """What is kept of a station: its player data, field by field, from radioko's own JSON; None when it is not one."""
    if not isinstance(x, dict) or not _slug_ok(x.get('slug')) or not isinstance(x.get('name'), str) or not x['name'].strip():
        return None
    if x['slug'][:2].upper() in NO_EDITION:
        return None
    streams = candidates(x)
    if not streams:
        return None
    own, *alts = streams
    st = {'slug': x['slug'], 'name': x['name'].strip()[:120], **own,
          'uuid': x['uuid'] if isinstance(x.get('uuid'), str) and UUID.match(x['uuid']) else '',
          'logo': x['logo'] if logo_url(x.get('logo')) else ''}
    if isinstance(x.get('geo'), str) and re.match(r'^[A-Z]{2}$', x['geo']):
        st['geo'] = x['geo']
    if isinstance(x.get('m'), str):
        st['m'] = x['m'][:120]
    if isinstance(x.get('also'), str):
        st['also'] = x['also'][:200]
    if alts:
        st['alts'] = alts
    return st


def remember(lst, st, size):
    """A kept list with the newest first and each station once."""
    return [st, *[x for x in (lst if isinstance(lst, list) else []) if isinstance(x, dict) and x.get('slug') != st['slug']]][:size]


def counts_at_radio_browser(st):
    """Radio Browser hears of a play of its own records: a station of radioko's registry has a version-7 id it does not know."""
    u = st.get('uuid') or ''
    return len(u) == 36 and u[14] != '7'


# ---------- languages and the first country ----------
# The region a language is most often written in, for a locale that names no region ("de" → Germany, "pt" → Brazil).
LIKELY_REGION = {
    'af': 'ZA', 'am': 'ET', 'ar': 'EG', 'az': 'AZ', 'be': 'BY', 'bg': 'BG', 'bn': 'BD', 'bs': 'BA', 'ca': 'ES', 'cs': 'CZ',
    'cy': 'GB', 'da': 'DK', 'de': 'DE', 'el': 'GR', 'en': 'US', 'es': 'ES', 'et': 'EE', 'eu': 'ES', 'fa': 'IR', 'fi': 'FI',
    'fil': 'PH', 'fr': 'FR', 'ga': 'IE', 'gl': 'ES', 'gu': 'IN', 'he': 'IL', 'hi': 'IN', 'hr': 'HR', 'hu': 'HU', 'hy': 'AM',
    'id': 'ID', 'is': 'IS', 'it': 'IT', 'ja': 'JP', 'ka': 'GE', 'kk': 'KZ', 'km': 'KH', 'kn': 'IN', 'ko': 'KR', 'lo': 'LA',
    'lt': 'LT', 'lv': 'LV', 'mk': 'MK', 'ml': 'IN', 'mn': 'MN', 'mr': 'IN', 'ms': 'MY', 'mt': 'MT', 'my': 'MM', 'nb': 'NO',
    'ne': 'NP', 'nl': 'NL', 'nn': 'NO', 'no': 'NO', 'pa': 'IN', 'pl': 'PL', 'ps': 'AF', 'pt': 'BR', 'ro': 'RO', 'ru': 'RU',
    'si': 'LK', 'sk': 'SK', 'sl': 'SI', 'so': 'SO', 'sq': 'AL', 'sr': 'RS', 'sv': 'SE', 'sw': 'TZ', 'ta': 'IN', 'te': 'IN',
    'th': 'TH', 'tl': 'PH', 'uk': 'UA', 'ur': 'PK', 'uz': 'UZ', 'vi': 'VN', 'zh': 'CN', 'zu': 'ZA'}
# old codes some systems still use
OLD_CODES = {'iw': 'he', 'in': 'id', 'ji': 'yi'}


def parse_locale(tag):
    """'de_AT.UTF-8' or 'de-AT' → ('de', 'AT', script); ('', '', '') for C/POSIX or anything unreadable."""
    if not isinstance(tag, str):
        return '', '', ''
    t = tag.split('.')[0]
    mod = ''
    if '@' in t:
        t, mod = t.split('@', 1)
    parts = re.split(r'[_-]', t)
    lang = parts[0].lower()
    if not re.match(r'^[a-z]{2,3}$', lang) or lang in ('c', 'posix'):
        return '', '', ''
    lang = OLD_CODES.get(lang, lang)
    region = script = ''
    for p in parts[1:]:
        if re.match(r'^[A-Za-z]{4}$', p):
            script = p.title()
        elif re.match(r'^([A-Za-z]{2}|[0-9]{3})$', p):
            region = p.upper()
    if mod.lower() == 'latin':
        script = 'Latn'
    return lang, region, script


def default_edition(editions, languages):
    """The edition a new listener starts with: the system's languages in order, each by its region ("de_AT" → Austria),
    else by the region its language is most often written in; never Turkey; else the United States, else the first."""
    by_cc = {e['cc']: e['p'] for e in editions}
    for tag in languages:
        lang, region, _ = parse_locale(tag)
        if not lang:
            continue
        region = region or LIKELY_REGION.get(lang, '')
        if region and region not in NO_EDITION and region in by_cc:
            return by_cc[region]
    return by_cc.get('US') or next((e['p'] for e in editions if e['cc'] not in NO_EDITION), '')


def ui_language(tags, langs):
    """The app's language: the system's, matched to the languages radioko's words exist in; Traditional Chinese for
    Taiwan, Hong Kong and Macao; Norwegian in any form is nb; English otherwise."""
    for tag in tags:
        lang, region, script = parse_locale(tag)
        if not lang:
            continue
        if lang == 'zh':
            hant = script == 'Hant' or (not script and region in ('TW', 'HK', 'MO'))
            return 'zh-Hant' if hant and 'zh-Hant' in langs else 'zh'
        code = 'nb' if lang in ('no', 'nn') else lang
        if code in langs:
            return code
    return 'en'


def keyboard_dashes(text):
    """K60: text the app prints uses the keyboard hyphen; a station's own dash turns as it is shown."""
    return text.replace('\u2014', '-').replace('\u2013', '-') if isinstance(text, str) else text
