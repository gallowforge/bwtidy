"""
The only module that writes files.

Everything bwtidy writes describes your vault. Plans hold item names and URLs.
Backups hold whole items in clear text: passwords, TOTP seeds and notes. So:

  - every file is created with mode 0600, through a temporary file in the
    same folder and a rename, and never through a symbolic link;
  - backups go to ./backups, which is created 0700 and tightened to 0700 if
    it was wider;
  - the working folder must belong to you and must not be writable by anyone
    else, or a plan could be swapped between `plan` and `apply`;
  - a plan or backup that is read back must be a regular file of yours.

Nothing is written to a system temp directory.
"""

import datetime as dt
import glob
import hashlib
import json
import os
import secrets
import stat
import sys

BACKUPS = "backups"
POSIX = hasattr(os, "getuid")


def require_private_cwd():
    """Refuse to keep vault data in a folder other users can write to."""
    if not POSIX:
        return
    st = os.stat(".")
    if st.st_uid != os.getuid():
        sys.exit(f"{os.getcwd()} belongs to another user. bwtidy keeps plans and "
                 "backups in the folder it runs in.\n"
                 "Work in a folder of your own: mkdir -m 700 ~/bwtidy-work")
    if st.st_mode & 0o022:
        sys.exit(f"{os.getcwd()} is writable by other users "
                 f"(mode {stat.S_IMODE(st.st_mode):o}). bwtidy keeps plans and "
                 "backups in the folder it runs in.\n"
                 "Run: chmod go-w .   or work in a fresh folder: "
                 "mkdir -m 700 ~/bwtidy-work")


def write_private(path, text):
    """Create or replace `path` with mode 0600."""
    folder, name = os.path.split(path)
    tmp = os.path.join(folder, f".{name}.{os.getpid()}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(tmp, flags, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)       # replaces a symlink itself, never its target
    except BaseException:
        if os.path.lexists(tmp):
            os.unlink(tmp)
        raise


def write_json(path, obj):
    write_private(path, json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def read_json(path, missing):
    """Load a plan or backup. `missing` is what to say when it is not there."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        sys.exit(missing)
    if not stat.S_ISREG(st.st_mode):
        sys.exit(f"{path} is not a regular file. Refusing to read it.")
    if POSIX and (st.st_uid != os.getuid() or st.st_mode & 0o022):
        sys.exit(f"{path} belongs to, or can be written by, another user. "
                 "Refusing to act on it.")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except ValueError as e:
        sys.exit(f"{path} is not valid JSON: {e}")


def read_plan(path, kind, command):
    plan = read_json(path, f"No {path} here. Run: bwtidy {command} plan")
    if not isinstance(plan, dict) or plan.get("kind") != kind:
        sys.exit(f"{path} was not written by `bwtidy {command} plan` of this "
                 f"version. Run: bwtidy {command} plan")
    return plan


# ---- change tokens ---------------------------------------------------------
#
# A plan records a token for every item it is going to touch. `apply` computes
# the tokens again and refuses to run if one differs, so a plan can only be
# applied to the vault it was made from. The token is a salted SHA-256 of the
# whole item; the salt is random for each plan and stored beside the tokens.

def new_salt():
    return secrets.token_hex(16)


def token(salt, item):
    blob = json.dumps(item, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256((salt + blob).encode()).hexdigest()


def seen(salt, items):
    return {it["id"]: token(salt, it) for it in items}


def require_unchanged(plan, live, command, named):
    """Exit unless every item the plan names was recorded when the plan was
    made and is still exactly as it was then. `named` is every item id the
    plan is about to act on: an edited plan may drop steps, never add items."""
    if not set(named) <= set(plan["seen"]):
        sys.exit("The plan names an item it was not made for, so it has been edited to "
                 "cover more than was checked. Nothing was changed.\n"
                 f"Run: bwtidy {command} plan")
    gone = [i for i in plan["seen"] if i not in live]
    changed = [i for i, t in plan["seen"].items()
               if i in live and token(plan["salt"], live[i]) != t]
    if gone or changed:
        for i in changed:
            print(f"  changed since the plan: {live[i].get('name')}")
        sys.exit(f"{len(changed)} changed and {len(gone)} disappeared since the plan "
                 f"was made. Nothing was changed.\n"
                 f"Run: bwtidy {command} plan")


# ---- backups ---------------------------------------------------------------

def _backup_dir():
    if os.path.islink(BACKUPS) or (os.path.lexists(BACKUPS) and not os.path.isdir(BACKUPS)):
        sys.exit(f"./{BACKUPS} is not a real folder. Refusing to write backups into it.")
    os.makedirs(BACKUPS, mode=0o700, exist_ok=True)
    if POSIX:
        st = os.stat(BACKUPS)
        if st.st_uid != os.getuid():
            sys.exit(f"./{BACKUPS} belongs to another user.")
        if stat.S_IMODE(st.st_mode) != 0o700:
            os.chmod(BACKUPS, 0o700)
    return BACKUPS


def write_backup(kind, items, folders, trashed_as_dead=None):
    """Save whole items, in clear text, before they are changed. Returns the path.
    A merge also records which of them it trashes as dead, for `bwtidy polish`."""
    folder = _backup_dir()
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    path, n = os.path.join(folder, f"backup-{kind}-{stamp}.json"), 1
    while os.path.lexists(path):
        n += 1
        path = os.path.join(folder, f"backup-{kind}-{stamp}-{n}.json")
    write_json(path, {
        "bwtidy_backup": 2, "kind": kind,
        "created": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "folders": {fid: name for fid, name in folders.items()
                    if any(it.get("folderId") == fid for it in items)},
        **({} if trashed_as_dead is None else {"trashed_as_dead": trashed_as_dead}),
        "items": {it["id"]: it for it in items},
    })
    return path


def backups(kind=None):
    """Backups here, oldest first; only those of one kind if `kind` is given.
    Version 1.0 wrote merge backups next to the plans as backup-<stamp>.json."""
    found = glob.glob(os.path.join(BACKUPS, f"backup-{kind or '*'}-[0-9]*.json"))
    if kind in (None, "merge"):
        found += glob.glob("backup-[0-9]*.json")
    return sorted(found, key=lambda p: (os.path.getmtime(p), p))


def read_backup(path=None, kind=None):
    """Returns (path, {id: item}, {folder id: folder name})."""
    if not path:
        found = backups(kind)
        if not found:
            sys.exit(f"No backup in ./{BACKUPS}.")
        path = found[-1]
    data = read_json(path, f"No such backup: {path}")
    if isinstance(data, dict) and "bwtidy_backup" in data:
        return path, data["items"], data.get("folders", {})
    return path, data, {}          # version 1.0: a bare {id: item}


def written_files():
    """Every file bwtidy may have written in this folder, for `bwtidy clean`."""
    names = ["plan.json", "fingerprint.json", "rename_plan.json", "merge_plan.json",
             "final_plan.json", "cleanup.md", "demo-vault.json"]
    legacy = glob.glob("backup-*.json")
    inside = glob.glob(os.path.join(BACKUPS, "backup-*.json"))
    return [n for n in names if os.path.lexists(n)] + sorted(legacy) + sorted(inside)
