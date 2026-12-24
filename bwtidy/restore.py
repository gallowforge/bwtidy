"""
bwtidy restore: undo an apply from its backup.

    bwtidy restore [backup file]      default: the newest backup in ./backups

Every item in the backup is put back exactly as it was saved: out of the
trash if it was trashed, overwritten in place if it still exists, created
again (with a new id) if it was purged. A folder that no longer exists is
created again under its old name. A restore that was stopped can be run again:
what it had already created is recognised and not created twice.
"""

import sys

from . import confirm, store, vault
from .text import count

# Set by the server; `bw create` refuses or ignores them.
SERVER_KEYS = ("id", "object", "revisionDate", "creationDate", "deletedDate")


def content(item):
    """What an item holds, without its folder and what the server sets."""
    return {k: v for k, v in item.items() if k not in (*SERVER_KEYS, "folderId")}


def created_before(saved, live, trashed):
    """The ids in the backup that an earlier restore has already created again:
    the item is gone, and one with the same content but a new id is there."""
    others, done = [content(it) for i, it in live.items() if i not in saved], set()
    for iid, item in saved.items():
        if iid not in live and iid not in trashed and content(item) in others:
            others.remove(content(item))
            done.add(iid)
    return done


def run(args):
    store.require_private_cwd()
    vault.require_unlocked()
    path, saved, saved_folders = store.read_backup(args.backup)
    live = {it["id"]: it for it in vault.items()}
    trashed = {it["id"] for it in vault.trash()}
    folders = vault.folders()
    done = created_before(saved, live, trashed)

    print(f"Restoring {count(len(saved), 'item')} from {path}:")
    for iid, item in saved.items():
        how = ("out of the trash, then overwrite" if iid in trashed
               else "overwrite in place" if iid in live
               else "already created again" if iid in done else "create again")
        print(f"  {str(item.get('name'))[:38]:<38}  {how}")
    print("\nEach item goes back to exactly what the backup holds.\n"
          "Changes made to these items since then are lost.")
    if not confirm.proceed(args, f"Restore {count(len(saved), 'item')}?"):
        return

    by_name = {name: fid for fid, name in folders.items()}
    in_place = created = 0
    try:
        for iid, item in saved.items():
            if iid in done:
                continue
            fid = item.get("folderId")
            if fid and fid not in folders:
                name = saved_folders.get(fid)
                if name and name not in by_name:
                    by_name[name] = vault.create_folder(name)
                item = {**item, "folderId": by_name.get(name)}
            if iid in trashed:
                vault.restore_item(iid)
            if iid in trashed or iid in live:
                vault.edit_item(item)
                in_place += 1
            else:
                vault.create_item({k: v for k, v in item.items() if k not in SERVER_KEYS})
                created += 1
        vault.sync()
    except vault.BwError as e:
        sys.exit(f"{e}\nStopped after {in_place + created} of {len(saved) - len(done)}. "
                 "The backup is untouched; run the command again.")
    print(f"Restored {in_place} in place, created {created} again.")
    if created:
        print("Items created again have new ids and identical contents.")
