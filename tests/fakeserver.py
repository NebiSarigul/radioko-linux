#!/usr/bin/env python3
# radioko for Linux: a stand-in for radioko.com and Radio Browser on 127.0.0.1, for the silent self-test. Every stream it
# serves is silence made on the spot with ffmpeg (MP3 and AAC sent on and on like a live station, with a title every few
# seconds as Icecast sends it; an HLS playlist), so nothing a test plays can be heard, and no real station or counter is
# asked. Radio Browser's play counter is /rb/json/url/<uuid>; /_hits says which ids it heard.
#   python3 tests/fakeserver.py --media <dir> --ready <file>   (writes the port into <file> when it serves)
import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HITS = []
STATE = {'port': 0, 'media': ''}


def make_media(d):
    """Silent test streams (and two logos) in <d>; what could not be made is left out."""
    os.makedirs(os.path.join(d, 'hls'), exist_ok=True)
    have = {}
    ff = shutil.which('ffmpeg')
    src = ['-f', 'lavfi', '-i', 'anullsrc=r=44100:cl=stereo']
    jobs = {
        'silence.mp3': [*src, '-t', '20', '-c:a', 'libmp3lame', '-b:a', '64k', '-write_xing', '0', '-id3v2_version', '0', '-f', 'mp3'],
        'silence.aac': [*src, '-t', '20', '-c:a', 'aac', '-b:a', '64k', '-f', 'adts'],
        # a 4 s file where a live stream should be (a "not in your country" message): never counted as a play
        'short.mp3': [*src, '-t', '4', '-c:a', 'libmp3lame', '-b:a', '64k', '-f', 'mp3'],
    }
    for name, args in jobs.items():
        out = os.path.join(d, name)
        if not os.path.exists(out) and ff:
            subprocess.run([ff, '-v', 'error', '-y', *args, out], check=False)
        have[name] = os.path.exists(out) and os.path.getsize(out) > 1000
    hls = os.path.join(d, 'hls', 'index.m3u8')
    if not os.path.exists(hls) and ff:
        subprocess.run([ff, '-v', 'error', '-y', *src, '-t', '120', '-c:a', 'aac', '-b:a', '64k', '-f', 'hls', '-hls_time', '4',
                        '-hls_list_size', '0', '-hls_segment_filename', os.path.join(d, 'hls', 'seg%03d.ts'), hls], check=False)
    have['hls'] = os.path.exists(hls)
    magick = shutil.which('magick') or shutil.which('convert')
    for i, color in enumerate(('#1d4ed8', '#15803d')):
        out = os.path.join(d, f'logo{i}.webp')
        if not os.path.exists(out) and magick:
            subprocess.run([magick, '-size', '128x128', f'xc:{color}', '-fill', 'white', '-draw', 'circle 64,64 64,24', out], check=False)
        have[f'logo{i}'] = os.path.exists(out)
    return have


def lists(port, have):
    base = f'http://127.0.0.1:{port}'
    logo = ['/logos/' + '0' * 19 + '1.webp' if have.get('logo0') else '', '/logos/' + '0' * 19 + '2.webp' if have.get('logo1') else '']
    v4 = '11111111-2222-4333-8444-555555555555'
    v7 = '019a1b2c-3d4e-7f00-8a00-0123456789ab'
    stations = [
        # its own stream is gone: the app goes on to its other quality, and Radio Browser hears of the play once
        {'slug': 'us/test-fm', 'name': 'Test FM', 'stream': f'{base}/gone.mp3', 'hls': 0, 'f': 'mp3', 'uuid': v4, 'logo': logo[0],
         'm': 'Pop · Testville', 'alts': [{'stream': f'{base}/live/silence.mp3', 'hls': 0, 'f': 'mp3'}]},
        {'slug': 'us/jazz-test', 'name': 'Jazz Test Radio', 'stream': f'{base}/live/silence.mp3', 'hls': 0, 'f': 'mp3', 'uuid': v7,
         'logo': logo[1], 'm': 'Jazz and soul · Testville'},
    ]
    if have.get('silence.aac'):
        stations.append({'slug': 'us/test-aac', 'name': 'Test AAC', 'stream': f'{base}/live/silence.aac', 'hls': 0, 'f': 'aac',
                         'uuid': '', 'logo': '', 'm': 'News · Testville'})
    if have.get('hls'):
        stations.append({'slug': 'us/test-hls', 'name': 'Test HLS', 'stream': f'{base}/hls/index.m3u8', 'hls': 1, 'f': 'aac',
                         'uuid': '', 'logo': '', 'm': 'Talk · Testville'})
    if have.get('short.mp3'):
        stations.append({'slug': 'us/test-short', 'name': 'Test Short', 'stream': f'{base}/file/short.mp3', 'hls': 0, 'f': 'mp3',
                         'uuid': '22222222-3333-4444-8555-666666666666', 'logo': '', 'm': 'Talk · Testville'})
    for i in range(8):
        stations.append({'slug': f'us/filler-{i}', 'name': f'Filler {i}', 'stream': f'{base}/live/silence.mp3', 'hls': 0, 'f': 'mp3',
                         'uuid': '', 'logo': '', 'm': 'Rock · Testville'})
    editions = {'v': 1, 'built': 'test', 'langs': ['en', 'de'],
                'editions': [{'p': 'us', 'cc': 'US', 'n': len(stations)}, {'p': 'de', 'cc': 'DE', 'n': 1}, {'p': 'tr', 'cc': 'TR', 'n': 1}],
                'names': {'en': ['United States', 'Germany', 'Türkiye'], 'de': ['Vereinigte Staaten', 'Deutschland', 'Türkei']}}
    de = {'v': 1, 'ed': 'de', 'stations': [{'slug': 'de/test-de', 'name': 'Test DE', 'stream': f'{base}/live/silence.mp3', 'hls': 0, 'f': 'mp3'}]}
    return {'/ext/editions.json': editions, '/ext/us.json': {'v': 1, 'ed': 'us', 'stations': stations}, '/ext/de.json': de}


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.0'

    def log_message(self, fmt, *args):
        if os.environ.get('RADIOKO_DEBUG'):
            sys.stderr.write('fakeserver: ' + fmt % args + '\n')

    def _send(self, code, body=b'', ctype='application/json', extra=None):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        path = self.path.split('?')[0]
        media = STATE['media']
        if path in STATE['lists']:
            self._send(200, json.dumps(STATE['lists'][path]).encode())
        elif path.startswith('/rb/json/url/'):
            HITS.append(path.rsplit('/', 1)[-1])
            self._send(200, b'[{"ok":"true"}]')
        elif path == '/_hits':
            self._send(200, json.dumps(HITS).encode())
        elif path.startswith('/logos/') and path.endswith('.webp'):
            n = int(path[-6]) - 1
            f = os.path.join(media, f'logo{n}.webp')
            if os.path.exists(f):
                with open(f, 'rb') as fh:
                    self._send(200, fh.read(), 'image/webp')
            else:
                self._send(404)
        elif path.startswith('/hls/'):
            f = os.path.join(media, 'hls', os.path.basename(path))
            if os.path.exists(f):
                with open(f, 'rb') as fh:
                    self._send(200, fh.read(), 'application/vnd.apple.mpegurl' if f.endswith('.m3u8') else 'video/mp2t')
            else:
                self._send(404)
        elif path.startswith('/file/'):
            f = os.path.join(media, os.path.basename(path))
            if os.path.exists(f):
                with open(f, 'rb') as fh:
                    self._send(200, fh.read(), 'audio/mpeg')
            else:
                self._send(404)
        elif path.startswith('/live/'):
            self._live(os.path.join(media, os.path.basename(path)), titles='titles=0' not in self.path)
        else:
            self._send(404, b'{}')

    def _live(self, f, titles=True):
        """A file sent on and on at its own pace, as an Icecast server sends a live station (titles if asked for;
        ?titles=0: none, for the store screenshots, which show radioko's real stations)."""
        if not os.path.exists(f):
            self._send(404)
            return
        with open(f, 'rb') as fh:
            data = fh.read()
        meta = titles and self.headers.get('Icy-MetaData') == '1'
        metaint = 8192
        self.send_response(200)
        self.send_header('Content-Type', 'audio/aac' if f.endswith('.aac') else 'audio/mpeg')
        self.send_header('icy-name', 'radioko test')
        if meta:
            self.send_header('icy-metaint', str(metaint))
        self.end_headers()
        rate = 8000  # bytes a second (64 kbit/s)
        sent = 0
        pos = 0
        start = time.monotonic()
        n = 0
        try:
            while True:
                chunk = (data[pos:] + data)[:metaint]
                pos = (pos + metaint) % len(data)
                self.wfile.write(chunk)
                sent += len(chunk)
                if meta:
                    n += 1
                    title = f"StreamTitle='Test Artist - Quiet Song {n // 4 + 1}';".encode()
                    blocks = (len(title) + 15) // 16
                    self.wfile.write(bytes([blocks]) + title.ljust(blocks * 16, b'\0'))
                ahead = sent / rate - (time.monotonic() - start)
                if sent > 65536 and ahead > 0:  # the first 64 kB at once, then at the stream's own pace
                    time.sleep(ahead)
        except (BrokenPipeError, ConnectionResetError, OSError):
            return


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--media', required=True)
    ap.add_argument('--ready', required=True)
    ap.add_argument('--port', type=int, default=0)
    a = ap.parse_args()
    STATE['media'] = a.media
    have = make_media(a.media)
    srv = ThreadingHTTPServer(('127.0.0.1', a.port), Handler)
    srv.daemon_threads = True
    STATE['port'] = srv.server_address[1]
    STATE['lists'] = lists(STATE['port'], have)
    with open(a.ready, 'w') as f:
        f.write(str(STATE['port']))
    print(f"fakeserver: http://127.0.0.1:{STATE['port']}/ ({', '.join(k for k, v in have.items() if v)})", flush=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
