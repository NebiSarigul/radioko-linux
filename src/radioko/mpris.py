# radioko for Linux: MPRIS, so the keyboard's media keys, the desktop's sound menu and the lock screen show and control the
# station playing. The bus name is the one each sandbox lets the app own: org.mpris.MediaPlayer2.com.radioko.Radioko in
# Flatpak (the app's own ID, no permission needed) and org.mpris.MediaPlayer2.radioko in the snap (its mpris slot).
import hashlib
import os

from gi.repository import Gio, GLib

from . import net

XML = '''<node>
  <interface name="org.mpris.MediaPlayer2">
    <method name="Raise"/>
    <method name="Quit"/>
    <property name="CanQuit" type="b" access="read"/>
    <property name="CanRaise" type="b" access="read"/>
    <property name="HasTrackList" type="b" access="read"/>
    <property name="Identity" type="s" access="read"/>
    <property name="DesktopEntry" type="s" access="read"/>
    <property name="SupportedUriSchemes" type="as" access="read"/>
    <property name="SupportedMimeTypes" type="as" access="read"/>
  </interface>
  <interface name="org.mpris.MediaPlayer2.Player">
    <method name="Next"/>
    <method name="Previous"/>
    <method name="Pause"/>
    <method name="PlayPause"/>
    <method name="Stop"/>
    <method name="Play"/>
    <method name="Seek"><arg direction="in" name="Offset" type="x"/></method>
    <method name="SetPosition"><arg direction="in" name="TrackId" type="o"/><arg direction="in" name="Position" type="x"/></method>
    <method name="OpenUri"><arg direction="in" name="Uri" type="s"/></method>
    <signal name="Seeked"><arg name="Position" type="x"/></signal>
    <property name="PlaybackStatus" type="s" access="read"/>
    <property name="Rate" type="d" access="readwrite"/>
    <property name="Metadata" type="a{sv}" access="read"/>
    <property name="Volume" type="d" access="readwrite"/>
    <property name="Position" type="x" access="read"/>
    <property name="MinimumRate" type="d" access="read"/>
    <property name="MaximumRate" type="d" access="read"/>
    <property name="CanGoNext" type="b" access="read"/>
    <property name="CanGoPrevious" type="b" access="read"/>
    <property name="CanPlay" type="b" access="read"/>
    <property name="CanPause" type="b" access="read"/>
    <property name="CanSeek" type="b" access="read"/>
    <property name="CanControl" type="b" access="read"/>
  </interface>
</node>'''
PATH = '/org/mpris/MediaPlayer2'
ROOT = 'org.mpris.MediaPlayer2'
PLAYER = 'org.mpris.MediaPlayer2.Player'


def bus_name(app_id):
    # the snap's mpris slot (no name set) lets it own org.mpris.MediaPlayer2.<snap name>
    snap = os.environ.get('SNAP_INSTANCE_NAME') or os.environ.get('SNAP_NAME')
    return f'{ROOT}.{snap}' if snap else f'{ROOT}.{app_id}'


class Mpris:
    """`app` gives: player (player.Player), station() (the station in the player bar or None), where(st) (its country),
    play(), stop(), next(step), raise_window(), quit(), desktop_id."""

    def __init__(self, app, app_id):
        self.app = app
        self.conn = None
        self.reg = []
        self.name_id = 0
        self.owned = False
        self.last = {}
        self.name = bus_name(app_id)
        try:
            self.conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error:
            return  # no session bus (a test machine): no media controls
        info = Gio.DBusNodeInfo.new_for_xml(XML)
        for iface in info.interfaces:
            self.reg.append(self.conn.register_object(PATH, iface, self._call, self._get, self._set))
        self.name_id = Gio.bus_own_name_on_connection(self.conn, self.name, Gio.BusNameOwnerFlags.NONE, self._acquired, self._lost)

    def _acquired(self, *_):
        self.owned = True

    def _lost(self, *_):
        self.owned = False

    def close(self):
        if self.name_id:
            Gio.bus_unown_name(self.name_id)
            self.name_id = 0
        for r in self.reg:
            self.conn.unregister_object(r)
        self.reg = []

    # ---------- what it says ----------
    def _status(self):
        s = self.app.player.state
        return 'Playing' if s in ('live', 'connecting') else 'Stopped'

    def _metadata(self):
        st = self.app.station()
        if not st:
            return {'mpris:trackid': GLib.Variant('o', '/org/mpris/MediaPlayer2/TrackList/NoTrack')}
        track = '/com/radioko/Radioko/station/s' + hashlib.sha1(st['slug'].encode()).hexdigest()[:16]
        song = self.app.player.title if self.app.player.st is st or (self.app.player.st and self.app.player.st.get('slug') == st['slug']) else ''
        md = {'mpris:trackid': GLib.Variant('o', track),
              'xesam:title': GLib.Variant('s', song or st['name']),
              'xesam:artist': GLib.Variant('as', [st['name'] if song else (self.app.where(st) or 'radioko')]),
              'xesam:album': GLib.Variant('s', 'radioko')}
        art = net.logo_file(st.get('logo'))
        if art and os.path.exists(art):
            md['mpris:artUrl'] = GLib.Variant('s', GLib.filename_to_uri(art, None))
        return md

    def _props(self, iface):
        if iface == ROOT:
            return {'CanQuit': GLib.Variant('b', True), 'CanRaise': GLib.Variant('b', True), 'HasTrackList': GLib.Variant('b', False),
                    'Identity': GLib.Variant('s', 'radioko'), 'DesktopEntry': GLib.Variant('s', self.app.desktop_id),
                    'SupportedUriSchemes': GLib.Variant('as', []), 'SupportedMimeTypes': GLib.Variant('as', [])}
        has = self.app.station() is not None
        return {'PlaybackStatus': GLib.Variant('s', self._status()), 'Rate': GLib.Variant('d', 1.0),
                'Metadata': GLib.Variant('a{sv}', self._metadata()), 'Volume': GLib.Variant('d', self.app.player.volume),
                'Position': GLib.Variant('x', 0), 'MinimumRate': GLib.Variant('d', 1.0), 'MaximumRate': GLib.Variant('d', 1.0),
                'CanGoNext': GLib.Variant('b', has), 'CanGoPrevious': GLib.Variant('b', has), 'CanPlay': GLib.Variant('b', has),
                'CanPause': GLib.Variant('b', has), 'CanSeek': GLib.Variant('b', False), 'CanControl': GLib.Variant('b', True)}

    def _get(self, _conn, _sender, _path, iface, prop):
        return self._props(iface).get(prop)

    def _set(self, _conn, _sender, _path, iface, prop, value):
        if iface == PLAYER and prop == 'Volume':
            self.app.set_volume(value.unpack())
            return True
        return False

    def _call(self, _conn, _sender, _path, iface, method, _params, inv):
        if iface == ROOT:
            if method == 'Raise':
                self.app.raise_window()
            elif method == 'Quit':
                self.app.quit()
        elif method == 'Play':
            self.app.play()
        elif method in ('Pause', 'Stop'):
            self.app.stop()  # live radio: a pause is a stop
        elif method == 'PlayPause':
            self.app.stop() if self.app.player.state in ('live', 'connecting') else self.app.play()
        elif method == 'Next':
            self.app.next(1)
        elif method == 'Previous':
            self.app.next(-1)
        inv.return_value(None)

    def changed(self):
        """Tell the desktop what changed (PropertiesChanged with the player's properties that differ)."""
        if not self.conn or not self.reg:
            return
        now = self._props(PLAYER)
        diff = {k: v for k, v in now.items() if k not in ('Position',) and (k not in self.last or not self.last[k].equal(v))}
        self.last = now
        if diff:
            self.conn.emit_signal(None, PATH, 'org.freedesktop.DBus.Properties', 'PropertiesChanged',
                                  GLib.Variant('(sa{sv}as)', (PLAYER, diff, [])))
