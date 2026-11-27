# radioko for Linux: the player, GStreamer's playbin, following the rules of radioko's other players (the site's
# site/app.js and the browser extension's extension/offscreen.js): a station's streams tried in order (its own, then its
# other qualities), HTTPS only, a stream on a port other than 443 sent to the relay's copy after 6 s without an answer, HLS
# by GStreamer itself, a short file where a live stream should be not counted as sound, a stream that played and dropped
# connected again (up to 5 times), a fade-in from silence, and the play counted at Radio Browser once per press when
# sound comes. Audio only: video and subtitles in a stream are never decoded.
import os
import time

import gi

gi.require_version('Gst', '1.0')
from gi.repository import Gio, GLib, GObject, Gst  # noqa: E402

from . import net, rules  # noqa: E402

STEADY = 15      # seconds of sound after which a stream that dropped plays again for real
QUICK = 4        # drops in a row, each after less sound than that: the stream is given up
DEBUG = bool(os.environ.get('RADIOKO_DEBUG'))
# The measured format ("f" in radioko's station data) → what a decoder must take; a format GStreamer cannot decode here
# is passed over, an unknown one is simply tried.
CAPS = {'mp3': 'audio/mpeg, mpegversion=(int)1, layer=(int)3', 'mp2': 'audio/mpeg, mpegversion=(int)1, layer=(int)2',
        'aac': 'audio/mpeg, mpegversion=(int)4', 'he': 'audio/mpeg, mpegversion=(int)4', 'hev2': 'audio/mpeg, mpegversion=(int)4',
        'ogg-vorbis': 'audio/x-vorbis', 'ogg-opus': 'audio/x-opus', 'ogg-flac': 'audio/x-flac', 'flac': 'audio/x-flac',
        'opus': 'audio/x-opus', 'ac3': 'audio/x-ac3', 'ec3': 'audio/x-eac3'}
_decodes = {}


def _log(*a):
    if DEBUG:
        print('player:', *a, flush=True)


def can_decode(c):
    if c.get('hls') and not (Gst.ElementFactory.find('hlsdemux2') or Gst.ElementFactory.find('hlsdemux')):
        return False
    caps = CAPS.get(c.get('f') or '')
    if not caps:
        return True
    if caps not in _decodes:
        decoders = Gst.ElementFactory.list_get_elements(Gst.ELEMENT_FACTORY_TYPE_DECODER | Gst.ELEMENT_FACTORY_TYPE_MEDIA_AUDIO, Gst.Rank.MARGINAL)
        _decodes[caps] = bool(Gst.ElementFactory.list_filter(decoders, Gst.Caps.from_string(caps), Gst.PadDirection.SINK, False))
    return _decodes[caps]


def online():
    try:
        return Gio.NetworkMonitor.get_default().get_network_available()
    except Exception:  # noqa: BLE001
        return True


class Player(GObject.Object):
    """state: stopped, connecting, live, error; note: (connecting) reconnecting, slow; (error) unsupported, geo, offline.
    `title`: what the station says it plays now (its stream's title tag), else ''."""
    __gsignals__ = {
        'changed': (GObject.SignalFlags.RUN_FIRST, None, ()),
        'played': (GObject.SignalFlags.RUN_FIRST, None, (object,)),  # the first sound of a press
    }

    def __init__(self, silent=False):
        super().__init__()
        self.silent = silent
        self.pipe = Gst.ElementFactory.make('playbin', 'radioko')
        Gst.util_set_object_arg(self.pipe, 'flags', 'audio+soft-volume')
        if silent:
            # tests: nothing reaches a sound card
            sink = Gst.ElementFactory.make('fakesink', 'silent')
            sink.set_property('sync', True)
            self.pipe.set_property('audio-sink', sink)
            self.pipe.set_property('mute', True)
        bus = self.pipe.get_bus()
        bus.add_signal_watch()
        bus.connect('message', self._message)
        self.st = None
        self.state = 'stopped'
        self.note = ''
        self.title = ''
        self.volume = 0.8
        self.url = ''
        self.attempt = 0
        self.try_id = 0
        self.failed_try = 0
        self.cands = []
        self.cand_index = 0
        self.played_index = 0
        self.played_fb = False
        self.ok_sent = 0
        self.press_ok = False
        self.heard = None        # (attempt, when its sound began)
        self.retries = 0
        self.quick = 0
        self.held = 0
        self.held_len = 0
        self.ends = []
        self.cand_start = 0.0
        self.last_data = 0.0
        self.buffering = False
        self.prerolled = False
        self.timers = {}

    # ---------- timers ----------
    def _after(self, name, ms, fn):
        self._cancel(name)

        def run():
            self.timers.pop(name, None)
            fn()
            return False
        self.timers[name] = GLib.timeout_add(max(0, int(ms)), run)

    def _cancel(self, *names):
        for name in names:
            sid = self.timers.pop(name, None)
            if sid:
                GLib.source_remove(sid)

    def _set_state(self, state, note=''):
        self.state, self.note = state, note
        _log(state, note, self.url)
        self.emit('changed')

    # ---------- volume: a fade-in from silence at every start (a stream at full volume out of nowhere startles) ----------
    def _fade_to(self, to, ms=1500):
        self._cancel('fade')
        start = time.monotonic()
        self.pipe.set_property('volume', 0.0)

        def step():
            k = min(1.0, (time.monotonic() - start) * 1000 / ms)
            self.pipe.set_property('volume', to * k * k)
            if k < 1:
                self._after('fade', 50, step)
        self._after('fade', 50, step)

    def set_volume(self, v):
        self.volume = min(1.0, max(0.0, float(v)))
        if self.state == 'live' and 'fade' not in self.timers:
            self.pipe.set_property('volume', self.volume)

    # ---------- the pipeline ----------
    def _stop_media(self):
        for name in list(self.timers):
            self._cancel(name)
        self.pipe.set_state(Gst.State.NULL)
        bus = self.pipe.get_bus()
        bus.set_flushing(True)
        bus.set_flushing(False)
        self.buffering = False
        self.prerolled = False

    def play(self, st, again=False):
        self.attempt += 1
        n = self.attempt
        if not again:
            self.retries = self.quick = 0
            self.ends = []
            self.press_ok = False
            self.heard = None
        self.title = ''
        self.st = st
        self._stop_media()
        self._set_state('connecting', 'reconnecting' if again else '')
        if not again:
            # still no sound 8 s after the press: the start is slow (the streams keep being tried)
            self._after('note', 8000, lambda: n == self.attempt and self.state == 'connecting' and not self.note
                        and self._set_state('connecting', 'slow'))
        self.cands = [dict(c) for c in rules.candidates(st) if can_decode(c)]
        self.cand_index = self.played_index if again and self.played_index < len(self.cands) else 0
        if again and self.played_fb and self.cands and self.cands[self.cand_index].get('fb'):
            self.cands[self.cand_index]['via_fb'] = 'rc'
        if not self.cands:
            self._give_up(n, 'fmt')
            return
        self._start(n)

    def _start(self, n):
        c = self.cands[self.cand_index]
        self.try_id += 1
        tid = self.try_id
        self._cancel('start', 'port')
        self.url = c['fb'] if c.get('via_fb') else c['stream']
        override = os.environ.get('RADIOKO_TEST_STREAM')
        if override and not c.get('via_fb'):
            self.url = override  # tests: radioko's lists, a silent local stream in place of every station's
        self.pipe.set_state(Gst.State.NULL)
        bus = self.pipe.get_bus()
        bus.set_flushing(True)
        bus.set_flushing(False)
        self.buffering = False
        self.prerolled = False
        self.pipe.set_property('volume', 0.0)  # silent until it plays, then the fade-in
        self.cand_start = time.monotonic()
        self.last_data = 0.0
        self._after('start', 8000 if self.cand_index < len(self.cands) - 1 else 20000, lambda: self._slow(n))
        # a stream on a port other than 443 with no answer in 6 s: the relay's copy (a blocked port drops packets silently)
        if rules.other_port(c) and c.get('fb') and not c.get('via_fb'):
            def port():
                if n == self.attempt and tid == self.try_id and self.ok_sent != n and not self.prerolled and not self.last_data:
                    c['via_fb'] = 'pt'
                    self._start(n)
            self._after('port', 6000, port)
        self.pipe.set_property('uri', self.url)
        if self.pipe.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            GLib.idle_add(lambda: (self._fail(n, 'px'), False)[1])

    def _slow(self, n):
        """No sound in time: a start that is still receiving data gets up to 30 s."""
        if n != self.attempt:
            return
        now = time.monotonic()
        if now - self.last_data < 2.5 and now - self.cand_start < 30:
            self._after('start', 2000, lambda: self._slow(n))
            return
        self._fail(n, 'to')

    def _fail(self, n, k=''):
        """A start that never produced sound: the relay's copy of a stream on another port, then the station's next
        stream, then an error. A stream that had played: connect again."""
        if n != self.attempt or not self.st or self.failed_try == self.try_id:
            return
        self.failed_try = self.try_id
        self._cancel('port')
        if self.ok_sent == n or self.retries > 0:
            self._reconnect(k)
            return
        c = self.cands[self.cand_index] if self.cand_index < len(self.cands) else None
        if c and k != 'file' and rules.other_port(c) and c.get('fb') and not c.get('via_fb') and online():
            c['via_fb'] = k or 'x'
            self._start(n)
            return
        if self.cand_index < len(self.cands) - 1:
            self.cand_index += 1
            self._start(n)
            return
        self._give_up(n, k)

    def _give_up(self, n, k):
        """'fmt': no stream of this station plays here. A start that never played, of a station heard only in its own
        country (its `geo`): the app says where it can be heard; a stream that played and kept dropping is the plain error."""
        if n != self.attempt:
            return
        self._stop_media()
        note = ('unsupported' if k == 'fmt' else 'offline' if not online()
                else 'geo' if self.st and self.st.get('geo') and not str(k).startswith('drops.') else '')
        self._set_state('error', note)

    def _reconnect(self, k=''):
        """A stream that played and dropped: connect again, waiting a little longer each time, up to five times. Four drops
        in a row, each after less than STEADY s of sound, are the stream's fault: an error."""
        if not self.st:
            return
        now = time.monotonic()
        mine = self.heard and self.heard[0] == self.attempt
        if mine and now - self.heard[1] >= STEADY:
            self.retries = self.quick = 0
        if k != 'end' and mine and now - self.heard[1] < STEADY:
            self.quick += 1
            if self.quick >= QUICK:
                self._give_up(self.attempt, f'drops.{k}')
                return
        if self.retries >= 5:
            self._stop_media()
            self._set_state('error', '' if online() else 'offline')
            return
        st, n = self.st, self.attempt
        self._stop_media()
        self._set_state('connecting', 'reconnecting')
        wait = 0 if not self.retries and k == 'stall' else [1000, 2000, 4000, 8000, 15000][self.retries]

        def again():
            if n == self.attempt and self.st is st:
                self.retries += 1
                self.play(st, again=True)
        self._after('retry', wait, again)

    def stop(self):
        self.attempt += 1
        self._stop_media()
        self.title = ''
        self._set_state('stopped')

    # ---------- what the pipeline says ----------
    def _message(self, _bus, msg):
        t = msg.type
        if t == Gst.MessageType.ERROR:
            err, dbg = msg.parse_error()
            k = f'{err.domain}.{err.code}'
            _log('error', k, err.message, dbg)
            if self.ok_sent == self.attempt:
                self._reconnect(k)
            else:
                self._fail(self.attempt, k)
        elif t == Gst.MessageType.EOS:
            self._ended()
        elif t == Gst.MessageType.BUFFERING:
            pct = msg.parse_buffering()
            self.last_data = time.monotonic()
            if pct < 100:
                if not self.buffering:
                    self.buffering = True
                    self.pipe.set_state(Gst.State.PAUSED)
                    if self.state == 'live':
                        self._waiting()
            elif self.buffering:
                self.buffering = False
                self.pipe.set_state(Gst.State.PLAYING)
        elif t == Gst.MessageType.STATE_CHANGED and msg.src == self.pipe:
            _old, new, _pending = msg.parse_state_changed()
            if new in (Gst.State.PAUSED, Gst.State.PLAYING):
                self.prerolled = True
                self.last_data = time.monotonic()
            if new == Gst.State.PLAYING and not self.buffering:
                self._playing()
        elif t == Gst.MessageType.TAG:
            ok, title = msg.parse_tag().get_string('title')
            if ok and self.st:
                title = rules.keyboard_dashes(' '.join(title.split()))[:200]
                if title.strip(' -') and title != self.title and title.lower() != self.st['name'].lower():
                    self.title = title
                    self.emit('changed')

    def _playing(self):
        for name in ('start', 'stall', 'wait', 'note'):
            self._cancel(name)
        if not self.st or self.cand_index >= len(self.cands):
            return
        c = self.cands[self.cand_index]
        # A start that claims a short length where a live stream should be (a "not heard in your country" message, or a
        # live MP3 whose first frame carries a LAME Info tag): it plays, but counts only once it plays on past that length,
        # and ending there is a failed start. HLS is left out.
        if self.ok_sent != self.attempt and not self.press_ok and not c['hls']:
            ok, dur = self.pipe.query_duration(Gst.Format.TIME)
            if ok and 0 < dur < 120 * Gst.SECOND:
                if self.held != self.attempt:
                    self.held, self.held_len = self.attempt, dur
                    self._fade_to(self.volume)
                    self._after('held', 1000, self._proven)
                self._set_state('live')
                return
        self._counted(c)
        self._set_state('live')

    def _proven(self):
        if not self.st or self.held != self.attempt or self.ok_sent == self.attempt:
            return
        ok_d, dur = self.pipe.query_duration(Gst.Format.TIME)
        ok_p, pos = self.pipe.query_position(Gst.Format.TIME)
        if (ok_d and dur > self.held_len + Gst.SECOND) or (ok_p and pos > self.held_len + Gst.SECOND):
            self.held = 0
            self._counted(self.cands[self.cand_index], held=True)
            return
        self._after('held', 1000, self._proven)

    def _counted(self, c, held=False):
        """Sound that is a station's stream: counted once per press."""
        if not self.heard or self.heard[0] != self.attempt:
            self.heard = (self.attempt, time.monotonic())
        self.played_index = self.cand_index
        self.played_fb = bool(c.get('via_fb'))
        if self.ok_sent == self.attempt:
            return
        self.ok_sent = self.attempt
        if not held:
            self._fade_to(self.volume)
        if self.press_ok:
            return
        self.press_ok = True
        self.emit('played', self.st)
        # Radio Browser hears of the play (its terms); a station of radioko's own registry has a version-7 id it does not know
        if rules.counts_at_radio_browser(self.st):
            net.ping(rules.RB_CLICK + self.st['uuid'])

    def _waiting(self):
        """Stuck after it had played: connect again after 3 s without data (a stream still receiving data gets up to 10 s)."""
        n = self.attempt
        since = time.monotonic()
        self._after('wait', 1000, lambda: n == self.attempt and self.state == 'live' and self.buffering
                    and self._set_state('connecting'))

        def check():
            if n != self.attempt or self.state != 'connecting' or self.note:
                return
            now = time.monotonic()
            if now - self.last_data < 1.5 and now - since < 10:
                self._after('stall', 1000, check)
                return
            self._reconnect('stall')
        self._after('stall', 3000, check)

    def _ended(self):
        """The stream ended: a live station's server closed it, connect again; but the third end within 5 minutes is a file
        sent without its length, an error. A start held for its length that ended there: a failed start."""
        if self.st and self.held == self.attempt and self.ok_sent != self.attempt:
            self.held = 0
            if self.retries:
                self._give_up(self.attempt, 'file')
            else:
                self._stop_media()
                self._fail(self.attempt, 'file')
            return
        if not self.st or self.ok_sent != self.attempt:
            return
        now = time.monotonic()
        self.ends = [x for x in self.ends if now - x < 300] + [now]
        if len(self.ends) < 3:
            self._reconnect('end')
        else:
            self._give_up(self.attempt, 'file')
