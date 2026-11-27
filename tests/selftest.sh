#!/bin/sh
# radioko for Linux: the silent self-test (src/radioko/selftest.py) against a local stand-in (tests/fakeserver.py).
#   tests/selftest.sh <out dir> [fake|real] [command to start the app ...]
# fake (default): the stand-in's lists and silent streams. real: radioko.com's lists and logos (the store screenshots), every
# stream replaced by the stand-in's silence and Radio Browser's counter by the stand-in's, so no real play is counted.
# The command defaults to this source tree (tools/dev.py); the workflows pass "flatpak run ..." or "snap run radioko".
# Nothing is heard: the app plays into GStreamer's fakesink, muted, and every stream is silence.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
out=$1
mode=${2:-fake}
shift; [ $# -gt 0 ] && shift
mkdir -p "$out"
out=$(cd "$out" && pwd)
media=${RADIOKO_TEST_MEDIA:-$out/.media}
mkdir -p "$media"
ready=$out/.port
rm -f "$ready" "$out/result.json"
python3 "$here/fakeserver.py" --media "$media" --ready "$ready" &
srv=$!
trap 'kill $srv 2>/dev/null || true' EXIT INT TERM
i=0
while [ ! -s "$ready" ]; do
  i=$((i + 1))
  [ $i -gt 900 ] && { echo "selftest: the stand-in server did not start"; exit 1; }
  sleep 0.1
done
port=$(cat "$ready")
export RADIOKO_SELFTEST="$out" RADIOKO_SILENT=1 RADIOKO_RB_CLICK="http://127.0.0.1:$port/rb/json/url/"
export RADIOKO_LANG="${RADIOKO_LANG:-en}"
# (a home of its own: the test never touches the favorites of whoever runs it)
export XDG_DATA_HOME="$out/.xdg/data" XDG_CACHE_HOME="$out/.xdg/cache" XDG_CONFIG_HOME="$out/.xdg/config"
if [ "$mode" = real ]; then
  export RADIOKO_TEST_STREAM="http://127.0.0.1:$port/live/silence.mp3?titles=0" RADIOKO_EDITION="${RADIOKO_EDITION:-us}"
else
  export RADIOKO_ORIGIN="http://127.0.0.1:$port" RADIOKO_EDITION=us RADIOKO_SELFTEST_QUERY="${RADIOKO_SELFTEST_QUERY:-jazz}"
  # (AAC, HLS in MPEG-TS, and a short file where a live stream should be: an error, never counted)
  export RADIOKO_SELFTEST_ALSO="${RADIOKO_SELFTEST_ALSO:-us/test-aac=live us/test-hls=live us/test-short=error}"
fi
status=0
if [ $# -gt 0 ]; then "$@" || status=$?; else python3 "$here/../tools/dev.py" || status=$?; fi
[ -s "$out/result.json" ] || { echo "selftest: no result.json (the app did not finish its checks)"; exit 1; }
exit $status
