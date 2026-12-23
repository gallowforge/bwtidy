#!/usr/bin/env python3
"""The 1.0 name for `bwtidy dupes`. Kept so existing commands keep working."""

import sys

from bwtidy.cli import main

if __name__ == "__main__":
    sys.exit(main(["dupes", *sys.argv[1:]]))
