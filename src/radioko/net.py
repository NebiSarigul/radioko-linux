# radioko for Linux: what the app asks the network for, off the main thread: radioko.com's lists (a copy kept for a start
# without the network), the logos radioko hosts (kept as PNG files, which the desktop's media controls can read too), and
# Radio Browser's play counter. Nothing else leaves the app: no account, no tracking.
import hashlib
import json
import os
import threading
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import gi

gi.require_version('Gdk', '4.0')
gi.require_version('GdkPixbuf', '2.0')
gi.require_version('Gst', '1.0')
from gi.repository import Gdk, GdkPixbuf, GLib, Gst  # noqa: E402

from . import rules  # noqa: E402

VERSION = '0'
TIMEOUT = 20
# (the lists and the play counter never wait behind a country's 300 logos)
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='radioko-net')
_logo_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix='radioko-logos')


def user_agent():
    return f'radioko-linux/{VERSION} (+https://radioko.com)'


def cache_dir(*parts):
    d = os.path.join(GLib.get_user_cache_dir(), 'radioko', *parts)
    os.makedirs(d, exist_ok=True)
    return d


def _get(url, timeout=TIMEOUT):
    req = urllib.request.Request(url, headers={'User-Agent': user_agent(), 'Accept': '*/*'})
    with urllib.request.urlopen(req, timeout=timeout) as res:  # noqa: S310 (https only, radioko's own addresses)
        return res.read()


def _later(cb, *args):
    GLib.idle_add(lambda: (cb(*args), False)[1])


def get_json(path, cb):
    """radioko.com's JSON at `path` ('/ext/editions.json'): cb(data, from_copy) on the main thread; the copy kept from the
    last time when the network fails; cb(None, False) when there is neither."""
    keep = os.path.join(cache_dir('lists'), path.strip('/').replace('/', '_'))

    def work():
        try:
            data = json.loads(_get(rules.ORIGIN + path).decode('utf-8'))
            tmp = f'{keep}.{threading.get_ident()}.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(data, f)
            os.replace(tmp, keep)
            _later(cb, data, False)
        except Exception:  # noqa: BLE001 (offline, a timeout, a broken answer: the kept copy)
            try:
                with open(keep, encoding='utf-8') as f:
                    _later(cb, json.load(f), True)
            except Exception:  # noqa: BLE001
                _later(cb, None, False)
    _pool.submit(work)


def ping(url):
    """A GET whose answer nobody reads (Radio Browser's play counter)."""
    def work():
        try:
            _get(url, timeout=10)
        except Exception:  # noqa: BLE001 (a counter only)
            pass
    _pool.submit(work)


# ---------- logos ----------
_textures = {}      # logo path → Gdk.Texture (or None: it could not be read)
_waiting = {}       # logo path → [callbacks]


def logo_file(logo):
    """Where a logo is kept as PNG ('' if it is not radioko's)."""
    if not rules.logo_url(logo):
        return ''
    return os.path.join(cache_dir('logos'), hashlib.sha1(logo.encode()).hexdigest()[:20] + '.png')


def _decode_with_gstreamer(data):
    """WebP through GStreamer's webpdec where gdk-pixbuf has no WebP reader: (width, height, stride, RGBA bytes) or None."""
    if not Gst.ElementFactory.find('webpdec'):
        return None
    pipe = Gst.parse_launch('appsrc name=src caps=image/webp ! webpdec ! videoconvert ! video/x-raw,format=RGBA ! appsink name=sink sync=false')
    try:
        src, sink = pipe.get_by_name('src'), pipe.get_by_name('sink')
        pipe.set_state(Gst.State.PLAYING)
        src.emit('push-buffer', Gst.Buffer.new_wrapped(bytes(data)))
        src.emit('end-of-stream')
        sample = sink.emit('try-pull-sample', 5 * Gst.SECOND)
        if not sample:
            return None
        s = sample.get_caps().get_structure(0)
        w, h = s.get_value('width'), s.get_value('height')
        buf = sample.get_buffer()
        ok, info = buf.map(Gst.MapFlags.READ)
        if not ok:
            return None
        try:
            raw = bytes(info.data)
        finally:
            buf.unmap(info)
        return w, h, len(raw) // h, raw
    finally:
        pipe.set_state(Gst.State.NULL)


def _fetch_logo(logo, path):
    """In a worker: the logo's WebP from radioko.com, read by gdk-pixbuf (or GStreamer), written as PNG at `path`.
    Returns True when the file is there."""
    data = _get(rules.logo_url(logo))
    tmp = f'{path}.{threading.get_ident()}.tmp'
    try:
        loader = GdkPixbuf.PixbufLoader()
        loader.write(data)
        loader.close()
        pix = loader.get_pixbuf()
        if pix is not None:
            pix.savev(tmp, 'png', [], [])
            os.replace(tmp, path)
            return True
    except GLib.Error:
        pass
    raw = _decode_with_gstreamer(data)
    if raw is None:
        return False
    w, h, stride, rgba = raw
    pix = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(rgba), GdkPixbuf.Colorspace.RGB, True, 8, w, h, stride)
    pix.savev(tmp, 'png', [], [])
    os.replace(tmp, path)
    return True


def logo(logo, cb):
    """cb(texture or None) on the main thread, at once when the logo is known."""
    if not rules.logo_url(logo):
        cb(None)
        return
    if logo in _textures:
        cb(_textures[logo])
        return
    if logo in _waiting:
        _waiting[logo].append(cb)
        return
    _waiting[logo] = [cb]
    path = logo_file(logo)

    def done(ok):
        tex = None
        if ok is True:
            try:
                tex = Gdk.Texture.new_from_filename(path)
            except GLib.Error:
                tex = None
        if ok != 'net':  # (the network's failure is tried again next time; a file that is not an image is not)
            _textures[logo] = tex
        for f in _waiting.pop(logo, []):
            f(tex)

    if os.path.exists(path):
        done(True)
        return

    def work():
        try:
            ok = _fetch_logo(logo, path)
        except (OSError, ValueError):  # offline, a timeout: the initials show for now
            ok = 'net'
        except Exception:  # noqa: BLE001 (not an image: the initials show)
            ok = False
        _later(done, ok)
    _logo_pool.submit(work)
