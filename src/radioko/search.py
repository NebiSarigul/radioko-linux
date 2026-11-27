# radioko for Linux: the station search of radioko.com and its other apps (site/search.js), the same rules in Python, so a
# query finds the same stations in the same order. tests/test_rules.py holds this copy to fixtures written by the site's own
# file (tools/search-fixture.mjs). In short: each word of the query is in the station's name, genre and place or in what
# else finds it (its name in the edition's own script, its frequencies), accents and case aside; the words any station
# could carry (radio, FM ...) are not needed; a frequency with its point, its comma or neither; the best first.
import re
import sys
import unicodedata

LATIN_FOLD = {'ß': 'ss', 'ø': 'o', 'æ': 'ae', 'œ': 'oe', 'ł': 'l', 'đ': 'd', 'ð': 'd', 'þ': 'th', 'ı': 'i', 'ħ': 'h', 'ŋ': 'ng',
              'ə': 'e', 'ǝ': 'e', 'ſ': 's', 'ŀ': 'l', 'ŧ': 't', 'ĸ': 'k', 'ƒ': 'f'}
_LATIN_RE = re.compile('[' + ''.join(LATIN_FOLD) + ']')
_MARKS = re.compile('[̀-ͯ]')
GREEK_KEYS = {'α': 'a', 'β': 'b', 'ψ': 'c', 'δ': 'd', 'ε': 'e', 'φ': 'f', 'γ': 'g', 'η': 'h', 'ι': 'i', 'ξ': 'j', 'κ': 'k', 'λ': 'l',
              'μ': 'm', 'ν': 'n', 'ο': 'o', 'π': 'p', 'ρ': 'r', 'σ': 's', 'τ': 't', 'θ': 'u', 'ω': 'v', 'ς': 'w', 'χ': 'x', 'υ': 'y',
              'ζ': 'z'}


def _build_word_class():
    """[\\p{L}\\p{M}\\p{N}] for Python's re, which has no \\p{}: letters and numbers are \\w less the underscore; the marks
    (a Devanagari or Thai vowel sign) are listed by range."""
    ranges = []
    start = prev = None
    for cp in [*range(0x300, 0x20000), *range(0xE0100, 0xE01F0)]:
        if unicodedata.category(chr(cp))[0] == 'M':
            if start is None:
                start = prev = cp
            elif cp == prev + 1:
                prev = cp
            else:
                ranges.append((start, prev))
                start = prev = cp
    if start is not None:
        ranges.append((start, prev))
    marks = ''.join(re.escape(chr(a)) if a == b else f'{re.escape(chr(a))}-{re.escape(chr(b))}' for a, b in ranges)
    return f'(?:[^\\W_]|[{marks}])'


W = _build_word_class()
WORD_CHAR = re.compile(W)
_LETTER = re.compile(r'[^\W\d_]')


def _fold_keys(x):
    s = _MARKS.sub('', unicodedata.normalize('NFKD', str(x))).lower()
    return _LATIN_RE.sub(lambda m: LATIN_FOLD[m.group(0)], s)


def fold(x):
    return _fold_keys(x).replace('ς', 'σ')


def greek_keys(x):
    return re.sub('[α-ω]', lambda m: GREEK_KEYS.get(m.group(0), m.group(0)), x)


BARE_WORDS = {fold(w) for w in ['radio', 'radyo', 'raadio', 'radijas', 'radju', 'fm', 'am', 'mhz', 'khz', 'радио', 'радіо', 'радыё',
                                'фм', 'ράδιο', 'ραδιόφωνο', 'φμ', 'რადიო', 'ռադիո', 'רדיו', 'راديو', 'رادیو', 'إذاعة', 'اذاعة', 'ریڈیو',
                                'रेडियो', 'রেডিও', 'วิทยุ', 'ラジオ', '라디오']}
_DEPOINT = re.compile(r'([0-9])[.,](?=[0-9])')


def _de_point(x):
    return _DEPOINT.sub(r'\1', x)


_NAME_WORD = re.compile(f'{W}+(?:[.,][0-9]+)*')
_PLAIN_WORD = re.compile(f'{W}+')


def _name_words(x):
    return [w for w in (_de_point(m.group(0)) for m in _NAME_WORD.finditer(x)) if w not in BARE_WORDS]


def _name_lead(x):
    for m in _PLAIN_WORD.finditer(x):
        if m.group(0) not in BARE_WORDS:
            return x[m.start():]
    return x


UNSPACED = re.compile('[฀-໿က-႟ក-៿぀-ヿ㐀-鿿豈-﫿]')
_DIGIT = re.compile('[0-9]')


def _is_digit(c):
    return bool(c) and _DIGIT.match(c) is not None


def _word_char(c):
    return bool(c) and WORD_CHAR.match(c) is not None


def _edge(text, i):
    """A word starts or ends at i: at either end, by a space or a sign, or where letters turn to digits or back; not inside
    a frequency ("96.1" holds no word "1")."""
    a = text[i - 1] if i - 1 >= 0 else ''
    b = text[i] if i < len(text) else ''
    if not a or not b:
        return True
    c2 = text[i - 2] if i - 2 >= 0 else ''
    if _is_digit(c2) and a in '.,' and _is_digit(b):
        return False
    n1 = text[i + 1] if i + 1 < len(text) else ''
    if _is_digit(a) and b in '.,' and _is_digit(n1):
        return False
    return not _word_char(a) or not _word_char(b) or _is_digit(a) != _is_digit(b)


def _seek(text, w, whole=False):
    if UNSPACED.match(w[0]):
        return w in text
    i = text.find(w)
    while i >= 0:
        j = i + len(w)
        if _edge(text, i) and (not whole or (_edge(text, j) and not _word_char(text[j] if j < len(text) else ''))):
            return True
        i = text.find(w, i + 1)
    return False


def search_row(ed, slug, name, meta, logo, also):
    """A row of an edition's index, ready to match (site/search.js searchRow)."""
    all_ = fold(f"{name} {meta}{f' {also}' if also else ''}")
    own = fold(f"{name}{f' {also}' if also else ''}")
    n = fold(name)
    also_words = [w for w in _name_words(fold(also)) if _LETTER.search(w)] if also else None
    return [f'{ed}/{slug}', name, meta, f'/logos/{logo}.webp' if logo else '', all_, n, fold(also) if also else '',
            re.sub(r'\s+', '', all_), _de_point(all_), own, _de_point(own), re.sub(r'\s+', '', n), _name_lead(n), _name_words(n),
            also_words]


def _word_in(r, w, keyed):
    d = _de_point(w)
    if _seek(r[9], w) or _seek(r[10], d) or r[11].startswith(w):
        return 3
    if _seek(r[4], w) or _seek(r[8], d):
        return 2
    return 1 if len(w) > 1 and (w in r[4] or d in r[8] or (keyed and w in r[7])) else 0


def _rank_row(r, x):
    ws, need, bare, have, text, keyed = x['ws'], x['need'], x['bare'], x['have'], x['text'], x['keyed']
    glued = len(ws) > 1 and r[11].startswith(re.sub(r'\s+', '', text))
    how = 3
    if not glued:
        for w in need:
            how = min(how, _word_in(r, w, keyed))
            if not how:
                return None

    def all_in(lst):
        return bool(lst) and all(w in have for w in lst)
    whole = len(bare) > 0 and (all_in(r[13]) or all_in(r[14]))
    phrase = len(ws) > 1 and (glued or _seek(r[9], text, True) or _seek(r[10], _de_point(text), True))
    lacks = len([w for w in bare if not _seek(r[9], w)])
    lead = 2 if any(s.startswith(ws[0]) for s in (r[5], r[6], r[11])) else 1 if r[12].startswith(need[0]) else 0
    return (how, 1 if whole else 0, 1 if phrase else 0, -lacks, lead)


_BAND_AFTER = re.compile(r'^([0-9]{2,4}(?:[.,][0-9]+)?)(fm|am|mhz|khz)$')
_BAND_BEFORE = re.compile(r'^(fm|am)([0-9]{2,4}(?:[.,][0-9]+)?)$')


def search_hits(index, q):
    """The rows the query finds, best first (site/search.js searchHits)."""
    words = [w for w in re.split(r'\s+', _fold_keys(q)) if w]
    typed = []
    for w in words:
        m = _BAND_AFTER.match(w) or _BAND_BEFORE.match(w)
        typed.extend([m.group(1), m.group(2)] if m else [w])
    if not typed:
        return []
    reads = [lambda w: w.replace('ς', 'σ')]
    if re.search('[α-ω]', ''.join(typed)):
        reads.append(greek_keys)
    readings = []
    for read in reads:
        ws = [read(w) for w in typed]
        need = [w for w in ws if w not in BARE_WORDS]
        readings.append({'ws': ws, 'text': ' '.join(ws), 'keyed': read is greek_keys, 'need': need or ws,
                         'bare': [w for w in ws if w in BARE_WORDS] if need else [],
                         'have': set(_name_words(' '.join([*ws, *(read(w) for w in words)])))})
    hits = []
    for r in index:
        best = None
        for x in readings:
            s = _rank_row(r, x)
            if s is not None and (best is None or s > best):
                best = s
        if best is not None:
            hits.append((best, len(hits), r))
    # better first, then the index's own order (Python's tuples compare as site/search.js `better` does)
    hits.sort(key=lambda h: tuple(-v for v in h[0]) + (h[1],))
    return [h[2] for h in hits]


def search(stations, q, limit=60):
    """The app's search in an edition's list (extension/lib.js search): the station's name, its genre and place, and what
    else finds it."""
    rows = []
    for s in stations:
        r = search_row(s['slug'][:2], s['slug'][3:], s['name'], s.get('m') or '', '', s.get('also') or '')
        r.append(s)
        rows.append(r)
    return [r[-1] for r in search_hits(rows, q)][:limit]


if __name__ == '__main__':  # python3 search.py <list.json> <query>: a quick look
    import json
    data = json.load(open(sys.argv[1], encoding='utf-8'))
    for st in search(data['stations'], ' '.join(sys.argv[2:]), 10):
        print(st['slug'], '|', st['name'], '|', st.get('m', ''))
