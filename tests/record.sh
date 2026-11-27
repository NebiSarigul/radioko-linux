#!/bin/sh
# radioko for Linux: records the virtual screen ($DISPLAY, under xvfb-run) as a video without sound while a command runs
# (the demo video a Flathub submission asks for).
#   tests/record.sh <video.mp4> <command ...>
set -u
video=$1
shift
ffmpeg -loglevel error -y -f x11grab -framerate 15 -video_size "${RECORD_SIZE:-1280x800}" -i "$DISPLAY" -an \
  -c:v libx264 -preset veryfast -pix_fmt yuv420p "$video" &
rec=$!
status=0
"$@" || status=$?
kill -INT "$rec" 2>/dev/null
wait "$rec" 2>/dev/null
exit $status
