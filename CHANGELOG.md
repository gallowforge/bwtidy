# Changelog

All notable changes to bwtidy are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.2.2] - 2026-12-24

### Security

- **`make mutation` runs only in a sandbox.** This concerns only people who run
  `make mutation` in a clone; using bwtidy was never affected. That command runs
  the tests against the code with one step changed at a time, and in 1.2.0 and
  1.2.1 nothing kept a changed step from deleting or overwriting files outside
  the tests. No such change is known in this project; in another one, Verbatim,
  a run deleted everything its user had in `/tmp`. The run now sees a read-only
  file system, a private `/tmp` and home folder and no network, and can change
  only a copy of the clone. It needs Linux with bubblewrap. Without a sandbox,
  on macOS included, it refuses to start and says why.

## [1.2.1] - 2026-12-24

### Changed

- A merge backup records which entries were trashed as dead, so `polish` no
  longer needs the plan for that.
- `folders revert` and `rename revert` say why an entry is left alone: moved or
  renamed again since the apply, already as it was before, or no longer in the
  vault.

### Fixed

- `polish` compared a merge backup with whatever `merge_plan.json` was there. An
  entry that a later plan listed as dead was left out of the check, so its loss
  could be reported as "No data was lost". It now uses the list in the backup,
  or a plan it can prove the backup was made for. It says so when the plan here
  is another one, and when a backup from before this version names no such
  entries it excuses nothing.
- `folders revert` before an apply, with a target folder that did not exist yet,
  listed every entry without a folder as moved and saved it again.
- `rename` no longer cuts a detail it adds, such as a user name, in the middle of
  a word to stay within 40 characters. It adds one that fits whole, or a number.
- `fix` could make a name longer than 40 characters when it added a number.
- `rename plan` said it was "keeping current names" when the model failed,
  although the fixed rules still tidy them. The message now says that.
- One of a thing is written in the singular everywhere: "1 item", not "1 items".

## [1.2.0] - 2026-12-24

### Security

- An error from `bw` that quotes the session key could still print part of it:
  the message was cut to 200 characters before the key was taken out. The key
  is now taken out first.

### Added

- `CONTRIBUTING.md`: how to set up, where things are, one command for each
  suite, and what a change needs before it is merged.
- Mutation testing with `make mutation`, once a week on GitHub and on request.
  `docs/mutation-testing.md` has the score and the reason for every change to
  the code that the tests do not catch.
- 170 tests, among them one pass through every command that is compared word
  for word.

### Changed

- `merge` and `dead` now match `decommissioned` in the same way: against the
  entry's name and its hosts, in any letter case. An entry that `dead` does not
  list for that reason is no longer trashed by `merge`.
- `final` leaves an entry with a passkey as a login, because a note cannot hold
  one, and says so.

### Fixed

- `merge` trashed an entry for one address on a domain in `dead_domains` even if
  it also had an address that is not on the list. Every website of the entry must
  now be on a listed domain. Listed domains match in any letter case.
- `merge` matched `decommissioned` against the whole saved URL, path and query
  included, and an empty key matched every entry. A key written with a capital
  letter matched nothing.
- `final` lost the TOTP seed and the website addresses of a login it converted
  to a secure note. They are now written into the note.
- `final` stopped half-way with an error if `add_url` named an item that is not
  a login. Such an item is now left alone.
- `restore`, run again after an interruption, created the items it had already
  created a second time.
- `rename plan` never finished if two entries of one site had the same name of
  40 characters or more and nothing else to tell them apart.
- `dead --dns` ignored `dns_false_positives`.
- Two Home Assistant Cloud addresses under `ui.nabu.casa` were sometimes read as
  one site and sometimes as two, from one run to the next.
- `polish` listed entries under "different password" although their passwords
  were the same, and said that no data was lost when there was no backup to
  check.

## [1.1.0] - 2026-12-24

### Security

- The session key is no longer passed to `bw` as `--session <key>`, where any
  process on the machine could read it from the process list. `bw` now takes it
  from the `BW_SESSION` environment variable only.
- Item data is sent to `bw create` and `bw edit` on standard input. Before, the
  whole item, password and TOTP seed included, was an argument.
- A failing `bw` call no longer prints its arguments. The message names the
  step and the first line of `bw`'s own error.
- Every file bwtidy writes is created with mode 0600 whatever the umask is,
  replaces an older file that was readable by others, and is never written
  through a symbolic link. Backups go to `./backups`, mode 0700.
- bwtidy refuses to work in a folder other users can write to, and refuses a
  plan or backup that is not a plain file of yours.
- `merge_plan.json` lists URLs as host and path only. Before, it held the full
  saved URLs, which can carry a password or a token.
- Reports show URLs as host and path only, and control characters in an item
  name can no longer reach the terminal.
- Requests to the model ignore proxy settings from the environment and do not
  follow redirects, so they cannot be carried off the machine.
- An internal error prints one line. The traceback, which could quote vault
  data, is shown only with `BWTIDY_DEBUG=1`.

### Added

- One entry point, `bwtidy <command>`, with the commands `audit`, `dupes`,
  `dead`, `folders`, `rename`, `fix`, `merge`, `polish`, `final`, `restore` and
  `clean`. It installs as a command with `pipx install .` or
  `uv tool install .`.
- `--dry-run` on every command that changes the vault: print the change, then
  stop.
- A confirmation before every change. A run that is not at a terminal refuses
  unless it is given `--yes`.
- A check that nothing moved between plan and apply. Every plan records a
  salted hash of each item it covers, and an apply refuses if one of them has
  changed or disappeared, or if the plan was edited to name an item it never
  recorded.
- A clear refusal when `bw` is not installed, not logged in, or locked.
- `bwtidy restore [backup]` undoes any apply from its backup: out of the trash,
  overwritten in place, or created again with its folder.
- `bwtidy clean` lists and deletes the plans and backups in the current folder.
- `--export FILE` for `audit`, `dupes` and `dead`: read an unencrypted JSON
  export, individual or organisation, with no `bw` client. Encrypted, `.csv`
  and `.zip` exports are refused with a message that says what to do.
- `--demo` runs any command on the invented sample vault with a stand-in `bw`.
- Config keys `critical_folders` and `folders`, so the folder names are yours
  to choose.
- Any local server with the OpenAI chat API works for the model steps, set with
  `BWTIDY_MODEL_URL` and `BWTIDY_MODEL`. The only loaded model is picked
  automatically.
- `make verify` runs everything CI runs. CI now runs on Linux and macOS.
- `SECURITY.md`, this changelog, and packaging metadata in `pyproject.toml`.

### Changed

- Applying a plan now asks first. Scripts that ran `apply` unattended need
  `--yes`.
- Plans carry the new change records. A plan written by 1.0 is refused; run the
  `plan` step again.
- Backups are written to `./backups`. Backups written by 1.0 beside the plans
  are still found and restored.
- Organisation items are reported and never changed.
- A merge that would lose a TOTP seed, note, custom field, passkey or
  attachment held only by a duplicate is not planned, and the report says why.
  A merge keeps the surviving entry's own URL match rules.
- `final` keeps a folder that has gained an item since the plan, and no longer
  skips changed items without saying so.
- The audit report is narrower, shows the date an old entry was last changed
  and no longer counts the "No Folder" row as a folder.
- Python 3.11 or newer is required. 1.0 asked for 3.10.
- The README shows one plain terminal picture and real sessions as text.

### Removed

- `bwconfig.py`. The settings it read are unchanged and are now loaded by
  `bwtidy/config.py`.
- The default model name. bwtidy uses the model your server has loaded.
- The image generator for the old README and its pictures.

### Fixed

- `bwmerge.py restore` ignored errors and could create an item twice.
- `bwrename.py revert` without a plan, and a saved URL with a bad port, ended
  in a traceback.
- `cleanup.md` and the reports gave counts such as "1 passwords".

The 1.0 commands still work: `bwaudit.py`, `bwdupes.py`, `bwdead.py`,
`bwrename.py`, `bwfix.py`, `bwmerge.py`, `bwpolish.py`, `bwfinal.py`, and
`bwtidy.py plan|apply|verify|revert`.

## [1.0.0] - 2026-11-08

First release: nine scripts that audit a Bitwarden or Vaultwarden vault through
the `bw` client and tidy it step by step.

- `bwaudit.py`, `bwdupes.py` and `bwdead.py`: read-only reports on reused and
  weak passwords, missing second factors, duplicates and dead entries.
- `bwtidy.py`, `bwrename.py` and `bwfix.py`: folders and names proposed by a
  local model that is sent no password.
- `bwmerge.py`, `bwpolish.py` and `bwfinal.py`: merge duplicates, trash dead
  entries, check the result.
- A backup before every change, and an invented sample vault with a stand-in
  `bw` for the tests.

[Unreleased]: https://github.com/gallowforge/bwtidy/compare/v1.2.2...main
[1.2.2]: https://github.com/gallowforge/bwtidy/compare/v1.2.1...v1.2.2
[1.2.1]: https://github.com/gallowforge/bwtidy/compare/v1.2.0...v1.2.1
[1.2.0]: https://github.com/gallowforge/bwtidy/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/gallowforge/bwtidy/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/gallowforge/bwtidy/releases/tag/v1.0.0
