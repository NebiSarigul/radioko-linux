#!/bin/sh
# radioko for Linux: the store screenshots from a self-test's folder (tests/selftest.sh <dir> real, or the "flatpak"
# artifact of the GitHub workflow): each window with a soft shadow, as GNOME's screenshot tool takes it.
#   tools/screenshots.sh <self-test folder> <version>   → screenshots/<version>/{playing,search,countries,narrow}.png
# They are served at https://radioko.com/app/linux/<version>/<name>.png (data/com.radioko.Radioko.metainfo.xml).
set -eu
src=$1
version=$2
here=$(cd "$(dirname "$0")/.." && pwd)
out="$here/screenshots/$version"
mkdir -p "$out"
magick=$(command -v magick || command -v convert)
for name in playing search countries narrow; do
  "$magick" "$src/$name.png" \( +clone -background black -shadow 30x14+0+5 \) +swap -background none -layers merge +repage \
    -strip "$out/$name.png"
  echo "$out/$name.png"
done
