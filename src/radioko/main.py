# radioko for Linux: the app. A country (a radioko edition) and its featured stations from radioko.com's lists, search in
# that list, favorites and recently played (kept on this computer only), play and stop, the media keys and the desktop's
# sound menu (MPRIS), a sleep timer. Words: radioko's own, in the site's 40 languages (data/i18n, tools/strings.mjs).
import json
import os
import sys

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
gi.require_version('Gst', '1.0')
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gst, Gtk, Pango  # noqa: E402

from . import mpris, net, rules, search  # noqa: E402
from .player import Player  # noqa: E402

APP_ID = 'com.radioko.Radioko'
SLEEP_CHOICES = (15, 30, 45, 60, 90)


# ---------- words ----------
class Words:
    def __init__(self, datadir):
        d = os.path.join(datadir, 'i18n')
        self.langs = sorted(f[:-5] for f in os.listdir(d) if f.endswith('.json'))
        forced = os.environ.get('RADIOKO_LANG')
        self.lang = forced if forced in self.langs else rules.ui_language(GLib.get_language_names(), self.langs)
        with open(os.path.join(d, 'en.json'), encoding='utf-8') as f:
            self.words = json.load(f)
        if self.lang != 'en':
            with open(os.path.join(d, f'{self.lang}.json'), encoding='utf-8') as f:
                self.words.update(json.load(f))

    def __call__(self, key, **kw):
        text = self.words.get(key, key)
        for k, v in kw.items():
            text = text.replace('{' + k + '}', str(v))
        return text


# ---------- what is kept on this computer: the country picked, favorites, recently played, the volume ----------
class Store:
    def __init__(self):
        self.path = os.path.join(GLib.get_user_data_dir(), 'radioko', 'state.json')
        data = {}
        try:
            with open(self.path, encoding='utf-8') as f:
                data = json.load(f)
        except (OSError, ValueError):
            pass
        self.edition = data.get('edition') if isinstance(data.get('edition'), str) else ''
        self.fav = [s for s in map(rules.clean_station, data.get('fav') or []) if s][:rules.MAX_FAV]
        self.recent = [s for s in map(rules.clean_station, data.get('recent') or []) if s][:rules.MAX_RECENT]
        v = data.get('volume')
        self.volume = min(1.0, max(0.0, float(v))) if isinstance(v, (int, float)) else 0.8

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        data = {'v': 1, 'edition': self.edition, 'fav': self.fav, 'recent': self.recent, 'volume': round(self.volume, 3)}
        try:
            GLib.file_set_contents(self.path, json.dumps(data, ensure_ascii=False).encode('utf-8'))
        except GLib.Error as e:
            print(f'radioko: could not save {self.path}: {e.message}', file=sys.stderr)


# ---------- a station's logo: radioko's own, else its initials ----------
class Logo(Gtk.Box):
    def __init__(self, size):
        super().__init__(hexpand=False, vexpand=False, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self.set_size_request(size, size)
        self.set_overflow(Gtk.Overflow.HIDDEN)
        self.add_css_class('logo')
        self.stack = Gtk.Stack(hexpand=False, vexpand=False)
        self.letters = Gtk.Label(css_classes=['letters'], width_request=size, height_request=size)
        # (a Gtk.Image keeps the logo to the box's size, its own shape inside)
        self.picture = Gtk.Image(pixel_size=size - 8, width_request=size, height_request=size)
        self.stack.add_named(self.letters, 'letters')
        self.stack.add_named(self.picture, 'picture')
        self.append(self.stack)
        self.want = None

    def show(self, st):
        self.want = st.get('logo') if st else None
        self.letters.set_label(rules.initials(st['name']) if st else '')
        self.stack.set_visible_child_name('letters')
        self.remove_css_class('has-picture')
        if st and st.get('logo'):
            logo = st['logo']
            net.logo(logo, lambda tex: self._got(logo, tex))

    def _got(self, logo, tex):
        if tex is not None and logo == self.want:
            self.picture.set_from_paintable(tex)
            self.stack.set_visible_child_name('picture')
            self.add_css_class('has-picture')


# ---------- a station in a list ----------
class Card(Gtk.FlowBoxChild):
    def __init__(self, win, st):
        super().__init__()
        self.win, self.st = win, st
        self.add_css_class('station-child')
        box = Gtk.Box(spacing=12, css_classes=['card', 'station'])
        self.logo = Logo(56)
        self.logo.show(st)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER, hexpand=True)
        # (bounded natural widths: one long genre line must not widen every card of the grid)
        name = Gtk.Label(label=st['name'], xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, lines=2,
                         ellipsize=Pango.EllipsizeMode.END, max_width_chars=22, css_classes=['heading'])
        texts.append(name)
        if st.get('m'):
            meta = Gtk.Label(label=st['m'], xalign=0, ellipsize=Pango.EllipsizeMode.END, single_line_mode=True, max_width_chars=26,
                             css_classes=['dim-label', 'caption'], tooltip_text=st['m'])
            texts.append(meta)
        self.star = Gtk.Button(valign=Gtk.Align.CENTER, css_classes=['flat', 'circular'])
        self.star.connect('clicked', lambda *_: win.toggle_fav(self.st))
        box.append(self.logo)
        box.append(texts)
        box.append(self.star)
        self.set_child(box)
        self.box = box
        self.update()

    def update(self):
        fav = self.win.is_fav(self.st)
        self.star.set_icon_name('starred-symbolic' if fav else 'non-starred-symbolic')
        self.star.set_tooltip_text(self.win.t('fav_remove') if fav else self.win.t('fav_add'))
        p = self.win.player
        on = p.st is not None and p.st['slug'] == self.st['slug'] and p.state in ('live', 'connecting')
        if on:
            self.box.add_css_class('playing')
        else:
            self.box.remove_css_class('playing')


# ---------- a list of stations, or what stands in its place ----------
class StationList(Gtk.Stack):
    def __init__(self, win, kind):
        super().__init__(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.win, self.kind = win, kind
        self.stations = []
        self.flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, min_children_per_line=1,
                                max_children_per_line=4, column_spacing=12, row_spacing=12, valign=Gtk.Align.START,
                                activate_on_single_click=True, margin_top=18, margin_bottom=18, margin_start=18, margin_end=18)
        self.flow.connect('child-activated', lambda _f, child: win.play_station(child.st, self.stations))
        clamp = Adw.Clamp(maximum_size=1400, tightening_threshold=1000, child=self.flow)
        self.scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=clamp, vexpand=True)
        self.add_named(self.scroll, 'list')
        self.status = Adw.StatusPage(vexpand=True)
        self.add_named(self.status, 'status')
        spin = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
        self.spinner = Gtk.Spinner(width_request=32, height_request=32)
        self.loading_label = Gtk.Label(css_classes=['dim-label'])
        spin.append(self.spinner)
        spin.append(self.loading_label)
        self.add_named(spin, 'loading')

    def show_stations(self, stations, empty=None):
        self.stations = list(stations)
        self.spinner.stop()
        child = self.flow.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.flow.remove(child)
            child = nxt
        for st in self.stations:
            self.flow.append(Card(self.win, st))
        if not self.stations and empty:
            self.show_status(*empty)
        else:
            self.set_visible_child_name('list')
            self.scroll.get_vadjustment().set_value(0)

    def show_status(self, icon, title, description='', button=None):
        self.spinner.stop()
        self.status.set_icon_name(icon)
        self.status.set_title(title)
        self.status.set_description(description)
        self.status.set_child(button)
        self.set_visible_child_name('status')

    def show_loading(self, text):
        self.loading_label.set_label(text)
        self.spinner.start()
        self.set_visible_child_name('loading')

    def cards(self):
        child = self.flow.get_first_child()
        while child is not None:
            yield child
            child = child.get_next_sibling()


# ---------- the country list ----------
class CountryDialog(Adw.Dialog):
    def __init__(self, win):
        super().__init__(title=win.t('pick'), content_width=420, content_height=600)
        self.win = win
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        self.entry = Gtk.SearchEntry(placeholder_text=win.t('search'), margin_start=12, margin_end=12, margin_bottom=6)
        self.entry.connect('search-changed', lambda *_: self.listbox.invalidate_filter())
        self.entry.connect('activate', self._first)
        view.add_top_bar(self.entry)
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=['navigation-sidebar'])
        self.listbox.set_filter_func(self._filter)
        self.listbox.connect('row-activated', lambda _l, row: self._pick(row.edition))
        current = None
        for e in win.editions:
            row = Gtk.ListBoxRow()
            row.edition = e
            row.key = search.fold(e['name'])
            box = Gtk.Box(spacing=12, margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
            box.append(Gtk.Label(label=e['name'], xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END))
            if e['p'] == win.edition:
                box.append(Gtk.Image(icon_name='object-select-symbolic'))
                current = row
            row.set_child(box)
            self.listbox.append(row)
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=self.listbox, vexpand=True)
        view.set_content(scroll)
        self.set_child(view)
        self.set_focus(self.entry)
        if current is not None:
            GLib.idle_add(lambda: (current.grab_focus(), self.entry.grab_focus(), False)[2])

    def _filter(self, row):
        q = search.fold(self.entry.get_text().strip())
        return not q or q in row.key or q == row.edition['cc'].lower()

    def _first(self, *_):
        row = self.listbox.get_first_child()
        while row is not None:
            if isinstance(row, Gtk.ListBoxRow) and row.get_child_visible() and self._filter(row):
                self._pick(row.edition)
                return
            row = row.get_next_sibling()

    def _pick(self, e):
        self.close()
        self.win.load_edition(e['p'])


# ---------- the window ----------
class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='radioko')
        self.app = app
        self.t = app.t
        self.player = app.player
        self.store = app.store
        self.index = None
        self.editions = []
        self.edition = ''
        self.stations = []
        self.queue = []
        self.bar_station = self.store.recent[0] if self.store.recent else None
        self.sleep_left = 0
        self.sleep_id = 0
        self.inhibit_cookie = 0
        self.volume_save = 0
        self.set_default_size(980, 680)
        self.set_size_request(360, 480)

        # header: the country, the three lists, search, the menu
        header = Adw.HeaderBar()
        self.country = Adw.ButtonContent(icon_name='mark-location-symbolic', label='')
        if hasattr(self.country, 'set_can_shrink'):
            self.country.set_can_shrink(True)
        country_btn = Gtk.Button(child=self.country, tooltip_text=self.t('pick'))
        country_btn.connect('clicked', lambda *_: self.open_countries())
        header.pack_start(country_btn)
        self.views = Adw.ViewStack()
        self.lists = {}
        for name, title, icon in (('featured', self.t('featured'), 'radioko-waves-symbolic'), ('fav', self.t('favorites'), 'starred-symbolic'),
                                  ('recent', self.t('recent'), 'document-open-recent-symbolic')):
            lst = StationList(self, name)
            self.lists[name] = lst
            self.views.add_titled_with_icon(lst, name, title, icon)
        self.switcher = Adw.ViewSwitcher(stack=self.views, policy=Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(self.switcher)
        menu_btn = Gtk.MenuButton(icon_name='open-menu-symbolic', menu_model=self._menu(), tooltip_text=self.t('menu'))
        if hasattr(menu_btn, 'set_primary'):
            menu_btn.set_primary(True)
        header.pack_end(menu_btn)
        self.search_btn = Gtk.ToggleButton(icon_name='system-search-symbolic', tooltip_text=self.t('search'))
        header.pack_end(self.search_btn)

        # search in the country's list
        self.entry = Gtk.SearchEntry(placeholder_text=self.t('search_placeholder'), hexpand=True)
        self.entry.connect('search-changed', lambda *_: self._search())
        self.searchbar = Gtk.SearchBar(child=Adw.Clamp(maximum_size=600, child=self.entry))
        self.searchbar.connect_entry(self.entry)
        self.searchbar.set_key_capture_widget(self)
        self.searchbar.bind_property('search-mode-enabled', self.search_btn, 'active',
                                     GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE)
        self.searchbar.connect('notify::search-mode-enabled', lambda *_: self._search())
        self.results = StationList(self, 'search')
        self.content = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.content.add_named(self.views, 'views')
        self.content.add_named(self.results, 'search')

        # the player bar
        self.bar = self._player_bar()
        self.switcher_bar = Adw.ViewSwitcherBar(stack=self.views)

        view = Adw.ToolbarView()
        view.add_top_bar(header)
        view.add_top_bar(self.searchbar)
        view.set_content(self.content)
        view.add_bottom_bar(self.switcher_bar)
        view.add_bottom_bar(self.bar)
        self.set_content(view)

        # a narrow window: the lists' switcher moves to the bottom
        bp = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 640sp'))
        bp.add_setter(self.switcher_bar, 'reveal', True)
        bp.add_setter(self.switcher, 'visible', False)
        self.add_breakpoint(bp)

        self._actions()
        self.player.connect('changed', lambda *_: self.on_player())
        self.player.connect('played', lambda _p, st: self.on_played(st))
        self.connect('close-request', self._closing)
        self.views.connect('notify::visible-child-name', lambda *_: self._search_off())
        self.render_saved()
        self.render_bar()
        self.start()

    # ---------- menu, actions, keys ----------
    def _menu(self):
        menu = Gio.Menu()
        first = Gio.Menu()
        first.append(self.t('open'), 'win.open-page')
        menu.append_section(None, first)
        sleep = Gio.Menu()
        for m in SLEEP_CHOICES:
            sleep.append(self.t('sleep_minutes', n=m), f'win.sleep({m})')
        sleep.append(self.t('sleep_off'), 'win.sleep(0)')
        second = Gio.Menu()
        second.append_submenu(self.t('sleep'), sleep)
        menu.append_section(None, second)
        third = Gio.Menu()
        third.append(self.t('about'), 'app.about')
        menu.append_section(None, third)
        return menu

    def _actions(self):
        def add(name, fn, ptype=None):
            a = Gio.SimpleAction.new(name, GLib.VariantType.new(ptype) if ptype else None)
            a.connect('activate', fn)
            self.add_action(a)
            return a
        self.open_action = add('open-page', lambda *_: self.open_page())
        add('sleep', lambda _a, v: self.set_sleep(v.get_int32()), 'i')
        add('search', lambda *_: self.searchbar.set_search_mode(not self.searchbar.get_search_mode()))
        add('play-stop', lambda *_: self.toggle_play())
        add('stop', lambda *_: self.player.stop())
        add('view', lambda _a, v: self.views.set_visible_child_name(v.get_string()), 's')
        app = self.app
        app.set_accels_for_action('win.search', ['<Control>f'])
        app.set_accels_for_action('win.play-stop', ['<Control>space', 'AudioPlay'])
        app.set_accels_for_action('win.stop', ['AudioStop'])
        app.set_accels_for_action("win.view('featured')", ['<Control>1'])
        app.set_accels_for_action("win.view('fav')", ['<Control>2'])
        app.set_accels_for_action("win.view('recent')", ['<Control>3'])
        app.set_accels_for_action('window.close', ['<Control>w'])
        app.set_accels_for_action('app.quit', ['<Control>q'])

    # ---------- radioko.com's lists ----------
    def start(self):
        self.lists['featured'].show_loading(self.t('loading'))
        net.get_json('/ext/editions.json', self.on_index)

    def on_index(self, data, _from_copy):
        if not isinstance(data, dict) or not isinstance(data.get('editions'), list):
            retry = Gtk.Button(label=self.t('retry'), halign=Gtk.Align.CENTER, css_classes=['pill', 'suggested-action'])
            retry.connect('clicked', lambda *_: self.start())
            self.lists['featured'].show_status('network-offline-symbolic', self.t('unreachable'), '', retry)
            return
        self.index = data
        names = (data.get('names') or {}).get(self.app.t.lang) or (data.get('names') or {}).get('en') or []
        eds = []
        for i, e in enumerate(data['editions']):
            if not isinstance(e, dict) or not isinstance(e.get('p'), str) or not isinstance(e.get('cc'), str) or e['cc'] in rules.NO_EDITION:
                continue
            eds.append({'p': e['p'], 'cc': e['cc'], 'name': names[i] if i < len(names) and isinstance(names[i], str) else e['cc']})
        eds.sort(key=lambda e: GLib.utf8_collate_key(e['name'], -1))
        self.editions = eds
        if not eds:
            self.lists['featured'].show_status('network-offline-symbolic', self.t('unreachable'))
            return
        forced = os.environ.get('RADIOKO_EDITION')
        saved = forced or self.store.edition
        first = saved if any(e['p'] == saved for e in eds) else rules.default_edition(eds, GLib.get_language_names())
        self.load_edition(first)

    def load_edition(self, p):
        self.lists['featured'].show_loading(self.t('loading'))
        self.views.set_visible_child_name('featured')

        def got(data, _from_copy):
            if not isinstance(data, dict) or not isinstance(data.get('stations'), list):
                retry = Gtk.Button(label=self.t('retry'), halign=Gtk.Align.CENTER, css_classes=['pill', 'suggested-action'])
                retry.connect('clicked', lambda *_: self.load_edition(p))
                self.lists['featured'].show_status('network-offline-symbolic', self.t('unreachable'), '', retry)
                return
            self.edition = p
            self.store.edition = p
            self.store.save()
            self.stations = [s for s in map(rules.clean_station, data['stations']) if s]
            self.country.set_label(self.where_edition(p))
            self.lists['featured'].show_stations(self.stations)
            self._search()
        net.get_json(f'/ext/{p}.json', got)

    def where_edition(self, p):
        return next((e['name'] for e in self.editions if e['p'] == p), p)

    def where(self, st):
        """A station's country in the app's language (its edition's name)."""
        p = st['slug'][:2]
        return next((e['name'] for e in self.editions if e['p'] == p), '')

    def country_name(self, cc):
        return next((e['name'] for e in self.editions if e['cc'] == cc), cc)

    def open_countries(self):
        if self.editions:
            CountryDialog(self).present(self)

    # ---------- the lists ----------
    def render_saved(self):
        self.lists['fav'].show_stations(self.store.fav, ('starred-symbolic', self.t('favorites'), self.t('fav_empty')))
        self.lists['recent'].show_stations(self.store.recent, ('document-open-recent-symbolic', self.t('recent'), self.t('recent_empty')))

    def _search_off(self):
        if self.searchbar.get_search_mode() and self.views.get_visible_child_name() != 'featured':
            self.searchbar.set_search_mode(False)

    def _search(self):
        q = self.entry.get_text().strip()
        if not self.searchbar.get_search_mode():
            self.content.set_visible_child_name('views')
            return
        self.content.set_visible_child_name('search')
        if not q:
            self.results.show_status('system-search-symbolic', self.t('search'), self.t('search_placeholder'))
            return
        hits = search.search(self.stations, q, 60)
        self.results.show_stations(hits, ('system-search-symbolic', self.t('none', name=q)))

    def is_fav(self, st):
        return any(x['slug'] == st['slug'] for x in self.store.fav)

    def toggle_fav(self, st):
        if self.is_fav(st):
            self.store.fav = [x for x in self.store.fav if x['slug'] != st['slug']]
        else:
            self.store.fav = [st, *self.store.fav][:rules.MAX_FAV]
        self.store.save()
        self.lists['fav'].show_stations(self.store.fav, ('starred-symbolic', self.t('favorites'), self.t('fav_empty')))
        self.update_cards()
        self.render_bar()

    def update_cards(self):
        for lst in (*self.lists.values(), self.results):
            for card in lst.cards():
                card.update()

    # ---------- playing ----------
    def play_station(self, st, queue=None):
        self.bar_station = st
        if queue:
            self.queue = list(queue)
        self.player.play(st)

    def toggle_play(self):
        p = self.player
        if p.state in ('live', 'connecting'):
            p.stop()
        elif self.bar_station:
            self.play_station(self.bar_station)

    def next(self, step):
        q = self.queue or self.store.fav or self.stations
        cur = self.bar_station
        if not q:
            return
        i = next((k for k, s in enumerate(q) if cur and s['slug'] == cur['slug']), -1)
        self.play_station(q[(i + step) % len(q)] if i >= 0 else q[0])

    def on_played(self, st):
        self.store.recent = rules.remember(self.store.recent, st, rules.MAX_RECENT)
        self.store.save()
        self.lists['recent'].show_stations(self.store.recent, ('document-open-recent-symbolic', self.t('recent'), self.t('recent_empty')))

    def on_player(self):
        p = self.player
        playing = p.state in ('live', 'connecting')
        if playing and not self.inhibit_cookie and p.st:
            self.inhibit_cookie = self.app.inhibit(self, Gtk.ApplicationInhibitFlags.SUSPEND, p.st['name'])
        elif not playing and self.inhibit_cookie:
            self.app.uninhibit(self.inhibit_cookie)
            self.inhibit_cookie = 0
        self.render_bar()
        self.update_cards()
        self.app.mpris_changed()

    def open_page(self):
        st = self.bar_station
        if st:
            Gtk.UriLauncher(uri=rules.page_url(st['slug'])).launch(self, None, None, None)

    # ---------- the sleep timer ----------
    def set_sleep(self, minutes):
        if self.sleep_id:
            GLib.source_remove(self.sleep_id)
            self.sleep_id = 0
        self.sleep_left = max(0, minutes)
        if self.sleep_left:
            self.sleep_id = GLib.timeout_add_seconds(60, self._sleep_tick)
        self.render_bar()

    def _sleep_tick(self):
        self.sleep_left -= 1
        if self.sleep_left <= 0:
            self.sleep_id = 0
            self.player.stop()
            self.render_bar()
            return False
        self.render_bar()
        return True

    # ---------- the player bar ----------
    def _player_bar(self):
        bar = Gtk.Box(spacing=12, margin_top=8, margin_bottom=8, margin_start=12, margin_end=12, css_classes=['player'])
        self.bar_logo = Logo(48)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, hexpand=True)
        self.bar_name = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, css_classes=['heading'])
        self.bar_state = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, css_classes=['dim-label', 'caption'])
        texts.append(self.bar_name)
        texts.append(self.bar_state)
        self.bar_sleep = Gtk.Label(css_classes=['dim-label', 'caption'], visible=False)
        self.bar_star = Gtk.Button(valign=Gtk.Align.CENTER, css_classes=['flat', 'circular'])
        self.bar_star.connect('clicked', lambda *_: self.bar_station and self.toggle_fav(self.bar_station))
        adj = Gtk.Adjustment(value=self.store.volume, lower=0, upper=1, step_increment=0.05, page_increment=0.1)
        self.volume = Gtk.ScaleButton(adjustment=adj, valign=Gtk.Align.CENTER,
                                      icons=['audio-volume-muted-symbolic', 'audio-volume-high-symbolic',
                                             'audio-volume-low-symbolic', 'audio-volume-medium-symbolic'])
        if hasattr(self.volume, 'set_has_frame'):
            self.volume.set_has_frame(False)
        self.volume.connect('value-changed', lambda _b, v: self.set_volume(v, from_button=True))
        self.bar_play = Gtk.Button(valign=Gtk.Align.CENTER, css_classes=['circular', 'suggested-action', 'play'])
        self.bar_play.connect('clicked', lambda *_: self.toggle_play())
        for w in (self.bar_logo, texts, self.bar_sleep, self.bar_star, self.volume, self.bar_play):
            bar.append(w)
        return bar

    def set_volume(self, v, from_button=False):
        self.player.set_volume(v)
        self.store.volume = self.player.volume
        if not from_button:
            self.volume.set_value(self.player.volume)
        # (saved once the slider rests, not at every step of a drag)
        if self.volume_save:
            GLib.source_remove(self.volume_save)

        def save():
            self.volume_save = 0
            self.store.save()
            return False
        self.volume_save = GLib.timeout_add(800, save)
        self.app.mpris_changed()

    def render_bar(self):
        st = self.bar_station
        self.bar.set_visible(st is not None)
        self.open_action.set_enabled(st is not None)
        if not st:
            return
        p = self.player
        mine = p.st is not None and p.st['slug'] == st['slug']
        state = p.state if mine else 'stopped'
        if self.bar_logo.want != st.get('logo') or self.bar_name.get_label() != st['name']:
            self.bar_logo.show(st)
        self.bar_name.set_label(st['name'])
        if state == 'live':
            text = f"{self.t('live')} · {p.title}" if p.title else self.t('live')
        elif state == 'connecting':
            text = self.t('reconnecting') if p.note == 'reconnecting' else self.t('connecting')
        elif state == 'error':
            text = self.t('geo', name=self.country_name(st['geo'])) if p.note == 'geo' and st.get('geo') else self.t('error')
        else:
            text = st.get('m') or self.where(st)
        self.bar_state.set_label(text)
        self.bar_state.set_tooltip_text(text)
        on = state in ('live', 'connecting')
        self.bar_play.set_icon_name('media-playback-stop-symbolic' if on else 'media-playback-start-symbolic')
        self.bar_play.set_tooltip_text(self.t('stop_station', name=st['name']) if on else self.t('play_station', name=st['name']))
        fav = self.is_fav(st)
        self.bar_star.set_icon_name('starred-symbolic' if fav else 'non-starred-symbolic')
        self.bar_star.set_tooltip_text(self.t('fav_remove') if fav else self.t('fav_add'))
        self.bar_sleep.set_visible(self.sleep_left > 0)
        if self.sleep_left:
            self.bar_sleep.set_label(self.t('sleep_left', n=self.sleep_left))

    def _closing(self, *_):
        self.player.stop()
        if self.sleep_id:
            GLib.source_remove(self.sleep_id)
            self.sleep_id = 0
        return False


class App(Adw.Application):
    def __init__(self, version, datadir):
        flags = Gio.ApplicationFlags.DEFAULT_FLAGS if hasattr(Gio.ApplicationFlags, 'DEFAULT_FLAGS') else Gio.ApplicationFlags.FLAGS_NONE
        if os.environ.get('SNAP') or os.environ.get('RADIOKO_SELFTEST'):
            # the snap may not own its application ID on the session bus; tests run beside a copy that is open
            flags |= Gio.ApplicationFlags.NON_UNIQUE
        super().__init__(application_id=APP_ID, flags=flags)
        self.version = version
        self.datadir = datadir
        self.t = Words(datadir)
        # (the layout's direction follows the app's language, also where the system's locale differs)
        Gtk.Widget.set_default_direction(Gtk.TextDirection.RTL if self.t.lang in ('ar', 'he') else Gtk.TextDirection.LTR)
        self.store = Store()
        self.selftest = os.environ.get('RADIOKO_SELFTEST', '')
        self.player = Player(silent=bool(self.selftest or os.environ.get('RADIOKO_SILENT')))
        self.player.set_volume(self.store.volume)
        self.win = None
        self.mpris = None
        snap = os.environ.get('SNAP_INSTANCE_NAME') or os.environ.get('SNAP_NAME')
        self.desktop_id = f'{snap}_radioko' if snap else APP_ID
        quit_action = Gio.SimpleAction.new('quit', None)
        quit_action.connect('activate', lambda *_: self.quit())
        self.add_action(quit_action)
        about = Gio.SimpleAction.new('about', None)
        about.connect('activate', lambda *_: self.about())
        self.add_action(about)

    def do_startup(self):
        Adw.Application.do_startup(self)
        display = Gdk.Display.get_default()
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(self.datadir, 'style.css'))
        Gtk.StyleContext.add_provider_for_display(display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        icons = Gtk.IconTheme.get_for_display(display)
        icons.add_search_path(os.path.join(self.datadir, 'icons'))

    def do_activate(self):
        if self.win is None:
            self.win = Window(self)
            self.mpris = mpris.Mpris(self, APP_ID)
            if self.selftest:
                from . import selftest
                selftest.run(self, self.selftest)
        self.win.present()

    def do_shutdown(self):
        if self.mpris:
            self.mpris.close()
        if self.player.state != 'stopped':
            self.player.stop()
        Adw.Application.do_shutdown(self)

    # (what MPRIS asks of the app)
    def station(self):
        return self.win.bar_station if self.win else None

    def where(self, st):
        return self.win.where(st) if self.win else ''

    def play(self):
        if self.win and self.win.bar_station and self.player.state not in ('live', 'connecting'):
            self.win.play_station(self.win.bar_station)

    def stop(self):
        self.player.stop()

    def next(self, step):
        if self.win:
            self.win.next(step)

    def set_volume(self, v):
        if self.win:
            self.win.set_volume(v)

    def raise_window(self):
        if self.win:
            self.win.present()

    def mpris_changed(self):
        if self.mpris:
            self.mpris.changed()

    def about(self):
        kw = dict(application_name='radioko', application_icon=APP_ID, developer_name='radioko', version=self.version,
                  website='https://radioko.com', issue_url='mailto:info@radioko.com', copyright='© 2026 radioko',
                  license_type=Gtk.License.GPL_3_0, comments=self.t('free'))
        if hasattr(Adw, 'AboutDialog'):
            Adw.AboutDialog(**kw).present(self.win)
        else:
            Adw.AboutWindow(transient_for=self.win, **kw).present()


def main(version, datadir):
    GLib.set_prgname(APP_ID)
    GLib.set_application_name('radioko')
    net.VERSION = version
    Gst.init(None)
    Gtk.Window.set_default_icon_name(APP_ID)
    app = App(version, datadir)
    status = app.run(sys.argv)
    return getattr(app, 'selftest_status', None) or status
