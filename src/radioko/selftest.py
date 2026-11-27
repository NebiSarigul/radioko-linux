# radioko for Linux: a silent self-check of the running app, for the build machines (tests/selftest.sh, the GitHub
# workflows) and never on by itself: only RADIOKO_SELFTEST=<folder> starts it. It waits for the lists, plays the first
# station (into GStreamer's fakesink, muted: nothing is heard), checks MPRIS, a favorite, search and the country list, takes
# the screenshots, and writes <folder>/result.json; the app then quits (exit status 0 when every check passed).
import json
import os
import time
import traceback
import urllib.request

import gi

gi.require_version('Graphene', '1.0')
gi.require_version('Adw', '1')
gi.require_version('PangoCairo', '1.0')
from gi.repository import Adw, Gio, GLib, Graphene, Gtk, PangoCairo  # noqa: E402

from . import rules  # noqa: E402


def shot(widget, path):
    """The window as it is drawn (with any dialog over it), at the screen's scale; None when nothing is drawn yet."""
    w, h = widget.get_width(), widget.get_height()
    s = widget.get_scale_factor()
    snap = Gtk.Snapshot.new()
    snap.scale(s, s)
    Gtk.WidgetPaintable.new(widget).snapshot(snap, w, h)
    node = snap.to_node()
    if node is None:
        return None
    tex = widget.get_native().get_renderer().render_texture(node, Graphene.Rect().init(0, 0, w * s, h * s))
    tex.save_to_png(path)
    return [tex.get_width(), tex.get_height()]


def run(app, out):
    os.makedirs(out, exist_ok=True)
    # the screenshots as a new user sees them: the light style (unless asked), GNOME's close button on the right
    scheme = os.environ.get('RADIOKO_SELFTEST_SCHEME', 'light')
    Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK if scheme == 'dark' else Adw.ColorScheme.FORCE_LIGHT)
    settings = Gtk.Settings.get_default()
    settings.set_property('gtk-decoration-layout', ':close')
    # GNOME's interface font where this machine has it (Adwaita Sans since GNOME 48, Cantarell before)
    try:
        families = {f.get_name() for f in PangoCairo.FontMap.get_default().list_families()}
        font = next((f for f in ('Adwaita Sans', 'Cantarell') if f in families), None)
        if font:
            settings.set_property('gtk-font-name', f'{font} 11')
    except Exception:  # noqa: BLE001
        pass
    result = {'ok': False, 'checks': {}, 'shots': {}, 'started': time.strftime('%Y-%m-%dT%H:%M:%S')}
    win = app.win
    query = os.environ.get('RADIOKO_SELFTEST_QUERY', 'jazz')
    narrow = os.environ.get('RADIOKO_SELFTEST_NARROW', '412x760')

    def check(name, ok, detail=''):
        result['checks'][name] = {'ok': bool(ok), **({'detail': detail} if detail else {})}
        print(f"selftest: {'ok  ' if ok else 'FAIL'} {name} {detail}", flush=True)

    def finish():
        result['ok'] = all(c['ok'] for c in result['checks'].values()) and bool(result['checks'])
        with open(os.path.join(out, 'result.json'), 'w', encoding='utf-8') as f:
            json.dump(result, f, indent=1, ensure_ascii=False)
        print(f"selftest: {'PASSED' if result['ok'] else 'FAILED'} → {out}/result.json", flush=True)
        app.selftest_status = 0 if result['ok'] else 1
        app.quit()

    def screenshot(name):
        path = os.path.join(out, f'{name}.png')
        for _ in range(10):
            try:
                size = shot(win, path)
            except Exception as e:  # noqa: BLE001
                check(f'shot {name}', False, repr(e))
                return
            if size:
                result['shots'][name] = size
                return
            # (not drawn at this instant: the next frame)
            ctx = GLib.MainContext.default()
            t0 = time.monotonic()
            while time.monotonic() - t0 < 0.3:
                ctx.iteration(False)
        check(f'shot {name}', False, 'the window drew nothing')

    # the steps, one after another: (name, condition or None, timeout in s, action after the condition)
    def wait_for(cond, timeout, then, name):
        t0 = time.monotonic()

        def poll():
            try:
                ok = cond()
            except Exception:  # noqa: BLE001
                ok = False
            if ok:
                then(True)
                return False
            if time.monotonic() - t0 > timeout:
                check(name, False, f'not within {timeout} s')
                then(False)
                return False
            return True
        GLib.timeout_add(200, poll)

    def later(ms, fn):
        GLib.timeout_add(ms, lambda: (fn(), False)[1])

    def cards(lst):
        return list(lst.cards())

    steps = []

    def step(fn):
        steps.append(fn)
        return fn

    pace = int(os.environ.get('RADIOKO_SELFTEST_PACE', '0') or 0)  # ms between steps (the demo video)

    def go(*_):
        if pace and not getattr(go, 'paced', False):
            go.paced = True
            later(pace, go)
            return
        go.paced = False
        if not steps:
            finish()
            return
        fn = steps.pop(0)
        try:
            fn()
        except Exception:  # noqa: BLE001
            check(fn.__name__, False, traceback.format_exc(limit=3))
            finish()

    @step
    def lists():
        def then(ok):
            if ok:
                check('lists', True, f"{len(win.stations)} stations of {win.edition}, {len(win.editions)} countries")
                # (a moment for the first logos)
                first = cards(win.lists['featured'])[:12]
                want = min(6, sum(1 for c in first if c.st.get('logo')))
                wait_for(lambda: sum(1 for c in first if c.logo.stack.get_visible_child_name() == 'picture') >= want,
                         20, lambda ok2: (check('logos', ok2, f'{want} WebP logos shown') if ok2 else None, later(500, go)), 'logos')
            else:
                finish()
        wait_for(lambda: len(cards(win.lists['featured'])) > 0, 60, then, 'lists')

    @step
    def stations_shot():
        win.views.set_visible_child_name('featured')
        later(300, lambda: (screenshot('stations'), go()))

    @step
    def play():
        want = os.environ.get('RADIOKO_SELFTEST_STATION', '')
        st = next((s for s in win.stations if s['slug'] == want), win.stations[0])
        clicks = len(_hits())
        win.play_station(st, win.stations)

        def then(ok):
            p = app.player
            check('plays', ok, f"{st['slug']} via {p.url}")
            check('silent', p.silent and p.pipe.get_property('mute') and p.pipe.get_property('audio-sink') is not None,
                  'fakesink, muted')
            if ok:
                later(2500, lambda: (_after_play(st, clicks), go()))
            else:
                go()
        wait_for(lambda: app.player.state == 'live', 45, then, 'plays')

    def _after_play(st, clicks):
        hits = _hits()
        if hits is not None and os.environ.get('RADIOKO_RB_CLICK', '').startswith('http://127.0.0.1'):
            want = 1 if rules.counts_at_radio_browser(st) else 0
            check('radio-browser click', len(hits) - clicks == want, f'{len(hits) - clicks} count(s) for {st.get("uuid") or "no uuid"}')
        recent = win.store.recent and win.store.recent[0]['slug'] == st['slug']
        check('recently played', recent)
        screenshot('playing')

    def ask(m, method, args, done):
        """An asynchronous call to the app's own MPRIS name (a blocking one would wait on this very main loop)."""
        def back(conn, res):
            try:
                done(conn.call_finish(res).unpack(), None)
            except GLib.Error as e:
                done(None, e.message)
        dest, path, iface = (('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus') if method == 'NameHasOwner'
                             else (m.name, '/org/mpris/MediaPlayer2', 'org.freedesktop.DBus.Properties'))
        m.conn.call(dest, path, iface, method, args, None, Gio.DBusCallFlags.NONE, 5000, None, back)

    @step
    def media_controls():
        m = app.mpris
        if not m or not m.conn:
            check('mpris', True, 'no session bus here: not checked')
            go()
            return
        player = 'org.mpris.MediaPlayer2.Player'

        def owner(r, err):
            if err or not r[0]:
                check('mpris', False, err or f'{m.name} has no owner')
                go()
                return
            ask(m, 'Get', GLib.Variant('(ss)', (player, 'PlaybackStatus')), status)

        def status(r, err):
            if err:
                check('mpris', False, err)
                go()
                return
            ask(m, 'Get', GLib.Variant('(ss)', (player, 'Metadata')), lambda r2, e2: meta(r[0], r2, e2))

        def meta(st, r, err):
            md = r[0] if r else {}
            check('mpris', not err and st == 'Playing' and bool(md.get('xesam:title')),
                  err or f'{m.name}: {st}, "{md.get("xesam:title")}", art {"yes" if md.get("mpris:artUrl") else "no"}')
            go()
        ask(m, 'NameHasOwner', GLib.Variant('(s)', (m.name,)), owner)

    @step
    def formats():
        # tests: other kinds of stream, each to its expected end (RADIOKO_SELFTEST_ALSO="us/test-hls=live us/test-short=error")
        todo = [x.split('=', 1) for x in os.environ.get('RADIOKO_SELFTEST_ALSO', '').split() if '=' in x]
        before = _hits()
        bar, queue = win.bar_station, win.queue

        def one():
            if not todo:
                after = _hits()
                short = next((s for s in win.stations if s['slug'] == 'us/test-short'), None)
                if short and before is not None and after is not None:
                    check('short file not counted', after.count(short['uuid']) == before.count(short['uuid']))
                win.bar_station, win.queue = bar, queue
                win.play_station(bar, queue)
                wait_for(lambda: app.player.state == 'live', 45, lambda ok: go(), 'plays again')
                return
            slug, want = todo.pop(0)
            st = next((s for s in win.stations if s['slug'] == slug), None)
            if not st:
                check(f'plays {slug}', False, 'not in the list')
                one()
                return
            win.play_station(st)

            def then(ok):
                check(f'plays {slug}', ok, f'{app.player.state} via {app.player.url}')
                app.player.stop()
                later(300, one)
            wait_for(lambda: app.player.state == want, 45, then, f'plays {slug}')
        if not todo:
            go()
            return
        one()

    @step
    def favorite():
        st = win.bar_station
        before = win.is_fav(st)
        win.toggle_fav(st)
        ok = win.is_fav(st) != before and any(c.st['slug'] == st['slug'] for c in cards(win.lists['fav'])) != before
        check('favorite', ok)
        go()

    @step
    def find():
        win.searchbar.set_search_mode(True)
        win.entry.set_text(query)

        def then(ok):
            check('search', ok, f'"{query}": {len(cards(win.results))} found')
            later(300, lambda: (screenshot('search'), _search_done()))
        wait_for(lambda: win.content.get_visible_child_name() == 'search' and len(cards(win.results)) > 0, 10, then, 'search')

    def _search_done():
        win.entry.set_text('')
        win.searchbar.set_search_mode(False)
        go()

    @step
    def countries():
        win.open_countries()

        def then(ok):
            check('countries', ok)
            later(400, lambda: (screenshot('countries'), _countries_done()))
        wait_for(lambda: win.get_visible_dialog() is not None if hasattr(win, 'get_visible_dialog') else True, 5, then, 'countries')

    def _countries_done():
        d = win.get_visible_dialog() if hasattr(win, 'get_visible_dialog') else None
        if d:
            d.close()
        later(400, go)

    @step
    def favorites_shot():
        win.views.set_visible_child_name('fav')
        later(400, lambda: (screenshot('favorites'), win.views.set_visible_child_name('featured'), go()))

    @step
    def stop():
        app.player.stop()

        def then(ok):
            m = app.mpris
            if not (m and m.conn):
                check('stop', ok)
                go()
                return

            def got(r, err):
                status = r[0] if r else err
                check('stop', ok and status == 'Stopped', f'MPRIS says {status}')
                go()
            ask(m, 'Get', GLib.Variant('(ss)', ('org.mpris.MediaPlayer2.Player', 'PlaybackStatus')), got)
        wait_for(lambda: app.player.state == 'stopped', 5, then, 'stop')

    @step
    def narrow_shot():
        if not narrow:
            go()
            return
        w, h = (int(x) for x in narrow.split('x'))
        win.set_default_size(w, h)

        def then(ok):
            check('narrow layout', ok, f'{win.get_width()}x{win.get_height()}, switcher at the bottom')
            later(500, lambda: (screenshot('narrow'), go()))
        wait_for(lambda: win.get_width() <= w + 2 and win.switcher_bar.get_reveal(), 5, then, 'narrow layout')

    later(100, go)


def _hits():
    """Tests with a local stand-in for Radio Browser (tests/fakeserver.py): the counts it heard."""
    base = os.environ.get('RADIOKO_RB_CLICK', '')
    if not base.startswith('http://127.0.0.1'):
        return []
    try:
        root = base.split('/rb/')[0]
        with urllib.request.urlopen(f'{root}/_hits', timeout=5) as res:  # noqa: S310 (loopback test server)
            return json.loads(res.read().decode())
    except Exception:  # noqa: BLE001
        return None
