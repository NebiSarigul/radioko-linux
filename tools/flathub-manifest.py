#!/usr/bin/env python3
# radioko for Linux: com.radioko.Radioko.yml with its `type: dir` source replaced by a tag and its commit of the public
# repository, the form Flathub's linter checks (the CI lints it on tags). Plain text in, plain text out: no YAML library.
#   python3 tools/flathub-manifest.py --url https://github.com/<owner>/<repo>.git --tag v1.0.0 --commit <sha> > out.yml
import argparse
import os
import re
import sys

ap = argparse.ArgumentParser()
ap.add_argument('--url', required=True)
ap.add_argument('--tag', required=True)
ap.add_argument('--commit', required=True)
a = ap.parse_args()
if not re.fullmatch(r'[0-9a-f]{40}', a.commit):
    sys.exit('flathub-manifest: --commit must be a full 40-character commit id')
here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(here, 'com.radioko.Radioko.yml'), encoding='utf-8') as f:
    text = f.read()
block = re.search(r'( *)- type: dir\n(?:\1  .*\n|\1    .*\n)*', text)
if not block:
    sys.exit('flathub-manifest: no `type: dir` source found')
ind = block.group(1)
git = f'{ind}- type: git\n{ind}  url: {a.url}\n{ind}  tag: {a.tag}\n{ind}  commit: {a.commit}\n'
text = text[:block.start()] + git + text[block.end():]
text = re.sub(r'^# .*\n', '', text, flags=re.M)
sys.stdout.write(text)
