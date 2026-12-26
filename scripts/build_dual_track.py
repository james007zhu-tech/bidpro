#!/usr/bin/env python3
"""bidpro dual-track builder - backward-compatible CLI wrapper (v1.3).

Since v1.3 the builder supports four output modes in `build_tracks.py`.
This wrapper keeps the v1.2 command line working:

  --mode print       -> office-simplex  (file <stem>_print_original.html / _print_copy.html)
  --mode electronic  -> electronic      (file <stem>_electronic.html)
  --mode both        -> office-simplex + electronic   (default)

New modes (office-duplex, print-shop, all) and options (--binding, --gutter-mm,
--page-count, --paper-thickness-mm, --duplex) are passed through.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_tracks  # noqa: E402

VERSION = build_tracks.VERSION


def main(argv=None) -> int:
    return build_tracks.main(argv, legacy=True)


if __name__ == "__main__":
    sys.exit(main())
