#!/bin/sh
# radioko for Linux: this folder as the public repository's tree (the owner's public GitHub repository, which Flathub and
# the workflows build from): everything here, the workflows moved into .github/workflows/, and without the two tools that
# read radioko's private repository (tools/strings.mjs, tools/search-fixture.mjs; their output is committed here).
#   sh tools/export.sh <empty or existing clone folder>
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
dest=$1
mkdir -p "$dest/.github/workflows"
rsync -a --delete \
  --exclude .git --exclude .github --exclude .github-workflows-ready --exclude __pycache__ \
  --exclude tools/strings.mjs --exclude tools/search-fixture.mjs \
  "$here/" "$dest/"
cp "$here"/.github-workflows-ready/*.yml "$dest/.github/workflows/"
echo "export: $dest (commit and push from there; tag v<version> for a release)"
