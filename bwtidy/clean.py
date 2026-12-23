"""
bwtidy clean: delete what bwtidy wrote in this folder.

Plans, the fingerprint file, cleanup.md and every backup. Backups hold whole
items in clear text, so remove them once you are satisfied with the result.
After this there is no way to restore from them.

Deleting a file does not scrub it from an SSD or a copy-on-write filesystem.
Keep the working folder on an encrypted disk.
"""

import os

from . import confirm, store
from .text import count


def run(args):
    store.require_private_cwd()
    files = store.written_files()
    if not files:
        return print("Nothing of bwtidy's is in this folder.")
    for path in files:
        note = "  whole items in clear text" if "backup-" in path else ""
        print(f"  {path}{note}")
    print(f"\n{count(len(files), 'file')} to delete. "
          "After this, `bwtidy restore` has nothing left.")
    if not confirm.proceed(args, f"Delete {count(len(files), 'file')}?"):
        return
    for path in files:
        os.unlink(path)             # unlink removes a symlink itself, never its target
    if os.path.isdir(store.BACKUPS) and not os.path.islink(store.BACKUPS) \
            and not os.listdir(store.BACKUPS):
        os.rmdir(store.BACKUPS)
    print(f"Deleted {count(len(files), 'file')}.")
