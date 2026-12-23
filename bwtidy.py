#!/usr/bin/env python3
"""
bwtidy from a checkout:   python3 bwtidy.py <command>

The code is in the bwtidy/ package next to this file; Python prefers the
package over this file when both are named bwtidy. `python3 bwtidy.py --help`
lists the commands.
"""

import sys

from bwtidy.cli import main

if __name__ == "__main__":
    sys.exit(main())
