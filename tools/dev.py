#!/usr/bin/env python3
# radioko for Linux: the app from this source tree, without installing it (python3 tools/dev.py).
import os
import sys

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(root, 'src'))

from radioko import main  # noqa: E402

sys.exit(main.main('dev', os.path.join(root, 'data')))
