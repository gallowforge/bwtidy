#!/usr/bin/env python3
"""The 1.0 name for `bwtidy dead`. Kept so existing commands keep working."""

import sys

from bwtidy.cli import main

if __name__ == "__main__":
    sys.exit(main(["dead", *sys.argv[1:]]))
