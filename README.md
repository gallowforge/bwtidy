# bwtidy

Audit and tidy a Bitwarden or Vaultwarden vault on your own machine, where nothing changes until you have read the change and said yes.

[![ci](https://img.shields.io/github/actions/workflow/status/gallowforge/bwtidy/ci.yml?branch=main&style=flat&label=ci)](https://github.com/gallowforge/bwtidy/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/gallowforge/bwtidy?style=flat&label=release)](https://github.com/gallowforge/bwtidy/releases/latest)
[![licence](https://img.shields.io/github/license/gallowforge/bwtidy?style=flat&label=licence)](LICENSE)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/hero-dark.webp">
  <source media="(prefers-color-scheme: light)" srcset="docs/readme/hero-light.webp">
  <img src="docs/readme/hero-dark.webp" width="840" alt="Terminal session. The command python3 bwtidy.py --demo audit prints a report on an invented vault: 3 passwords shared across 6 entries, 5 weak passwords, 2 critical accounts with no second factor, 2 logins with no website, 1 entry not changed in 3 or more years. It ends: 16 items scanned, 13 flagged. Nothing was changed, and no password was printed.">
</picture>

[Quickstart](#quickstart) · [Commands](#commands) · [Your secrets](#what-happens-to-your-secrets) · [How it is tested](#how-it-is-tested) · [Limits](#limits) · [Changelog](CHANGELOG.md)

A password vault that has been in use for years fills up: the same account saved three times, logins for services that closed, one password shared by a bank and a forum, entries named `github.com`. The apps show one entry at a time, so it never gets cleaned up, and a bulk script is the last thing you want to run blind on the one place that holds every password you have.

bwtidy reads the vault through the official `bw` client, or from a JSON export, and reports what is wrong without printing a secret. When it changes something, it does so in steps you can stop at: a plan written to a file you can read and edit, a dry run that prints every change, and an apply that asks first, saves every item it is about to touch, and refuses if an item has changed since the plan was made. Deleted entries go to the Bitwarden trash. It is written with Python's standard library alone, so there is no package to install or trust.

bwtidy is an independent tool. It is not affiliated with or endorsed by Bitwarden.

## A run on the sample vault

Everything below is real output. `--demo` runs any command on the invented vault in [`examples/sample-vault.json`](examples/sample-vault.json) with a stand-in for `bw`, so you can repeat each step without a vault of your own.

Find accounts that were saved more than once:

```console
$ python3 bwtidy.py --demo dupes
demo: invented vault in ./demo-vault.json, fake bw. No real vault is touched.
SAME SITE, SAME USER, SAME PASSWORD: one account saved more than once (1)
  github.com  [alex@example.com]
    github.com                          github.com/login
    GitHub (copy)                       github.com

SAME SITE, SAME USER, DIFFERENT PASSWORD: check before touching (1)
  amazon.com  [alex@example.com]
    Amazon                              www.amazon.com
    Amazon (old)                        amazon.com/ap/signin

15 logins scanned. 2 entries would go if every group were collapsed.
Nothing was changed. `bwtidy merge plan` proposes the safe merges.
```

Plan the merge. Only entries with the same site, user and password are merged, and only entries you listed as dead in your config go to the trash:

```console
$ python3 bwtidy.py --demo merge plan
demo: invented vault in ./demo-vault.json, fake bw. No real vault is touched.
MERGE (1 group, 1 copy to the trash)
  github.com keeps 2 URLs
    takes over and trashes: GitHub (copy)

MOVE TO THE TRASH (2)
  Old Webhost                             moved to a new hosting provider
  Shut Down Store                         shut-down-store.example is listed in dead_domains

16 items now, 13 after apply.
Nothing was changed. Read merge_plan.json, then: bwtidy merge apply --dry-run
```

Look at exactly what the apply would do:

```console
$ python3 bwtidy.py --demo merge apply --dry-run
demo: invented vault in ./demo-vault.json, fake bw. No real vault is touched.
MERGE (1 group, 1 copy to the trash)
  github.com keeps 2 URLs
    takes over and trashes: GitHub (copy)

MOVE TO THE TRASH (2)
  Old Webhost                             moved to a new hosting provider
  Shut Down Store                         shut-down-store.example is listed in dead_domains

1 entry to update, 3 to move to the Bitwarden trash.

Dry run: nothing was changed.
```

If an entry is edited after the plan was made (here the password of `GitHub (copy)` was changed in between), the apply stops before it touches anything:

```console
$ python3 bwtidy.py --demo merge apply --yes
demo: invented vault in ./demo-vault.json, fake bw. No real vault is touched.
  changed since the plan: GitHub (copy)
1 changed and 0 disappeared since the plan was made. Nothing was changed.
Run: bwtidy merge plan
```

Sorting into folders and cleaning up names are the two steps that use a model, and it has to be one running on this machine. It is sent four fields per item and never a password:

```console
$ python3 bwtidy.py --demo folders plan
demo: invented vault in ./demo-vault.json, fake bw. No real vault is touched.
model: stand-in-keyword-rules
items: 16
  classifying 1-16 of 16

14 of 16 items would move:
     4  Shopping
     3  Infrastructure
     2  Development
     2  Social
     2  Uncategorized
     1  Gaming

Nothing was changed. Read plan.json, then: bwtidy folders apply --dry-run
```

## Why it is different

- **Reports name entries, never values.** No command prints a password, a TOTP seed, a note or a custom field. Website addresses are shown as host and path only, so a token inside a saved URL is not shown either.
- **A plan is a file.** Every command that changes the vault first writes what it intends to do as JSON in the current folder. You can read it, edit it, or delete it.
- **An apply checks that nothing moved.** A plan stores a salted hash of every item it covers. If one of them has changed or disappeared since, the apply refuses and asks for a new plan. You can take steps out of a plan; a plan edited to name an item it never recorded is refused too.
- **Nothing is deleted for good.** Entries go to the Bitwarden trash. Before any change, the affected items are saved whole to `./backups`, and `bwtidy restore` puts them back.
- **A merge does not lose data.** If a duplicate holds a TOTP seed, note, custom field, passkey or attachment that the surviving entry lacks, that merge is not planned at all and the report says why.
- **Secrets stay off the command line.** The session key is read by `bw` from the environment, and item data goes to `bw` on standard input. Neither appears in a process list.
- **Organisation items are left alone.** Reports include them. No command changes an item that belongs to an organisation or a collection.
- **Small enough to read.** Python's standard library, no packages to install, one module that runs `bw`, one that writes files, one that talks to the model.

## Quickstart

You need Python 3.11 or newer on Linux or macOS. A live vault also needs the [Bitwarden CLI](https://bitwarden.com/help/cli/), `bw`, logged in to your server. The two model steps need a local model server; everything else works without one.

**1. Try it on the invented vault.**

```console
$ git clone https://github.com/gallowforge/bwtidy
$ cd bwtidy
$ python3 bwtidy.py --demo audit
```

Every command accepts `--demo`. The demo keeps its vault in `./demo-vault.json`; `python3 bwtidy.py --demo clean` removes it and everything else the demo wrote.

**2. Install the command.** Either of these gives you `bwtidy` on your `PATH`:

```console
$ pipx install .
$ uv tool install .
```

Or install nothing and write `python3 /path/to/bwtidy/bwtidy.py` wherever this page says `bwtidy`.

**3. Read your own vault. Nothing is changed.** Work in a private folder, because plans and backups are written to the current folder:

```console
$ mkdir -m 700 ~/vault-tidy
$ cd ~/vault-tidy
$ export BW_SESSION="$(bw unlock --raw)"
$ bwtidy audit
$ bwtidy dupes
$ bwtidy dead
```

For a self-hosted server, point `bw` at it once with `bw config server https://vault.example.com` before `bw login`.

No `bw`? Export the vault as `.json` from any Bitwarden client and run the three reports on the file:

```console
$ bwtidy audit --export bitwarden_export.json
```

An export is your whole vault in clear text. Keep it in the private folder and delete it when you are done; `bwtidy clean` leaves it alone, because bwtidy did not write it.

**4. Change things, one step at a time.** Always in this order: plan, dry run, apply.

```console
$ bwtidy merge plan
$ bwtidy merge apply --dry-run
$ bwtidy merge apply
$ bwtidy polish
```

`apply` prints the same list as the dry run and waits for you to type `yes`. `folders`, `rename` and `final` follow the same three steps.

**5. Clean up.** Backups hold whole items in clear text. When you are sure you do not need to undo:

```console
$ bwtidy clean
$ bw lock
$ unset BW_SESSION
```

## Commands

| Command | What it does | Changes the vault |
| --- | --- | --- |
| `bwtidy audit` | Reused and weak passwords, critical accounts with no second factor, logins with no website, entries not changed in 3 or more years | no |
| `bwtidy dupes` | Groups entries that look like the same account, by how sure the match is | no |
| `bwtidy dead [--dns]` | Writes `cleanup.md`, a checklist of entries that are probably dead, with the evidence beside each | no |
| `bwtidy folders plan` | Asks the local model which folder each item belongs in, writes `plan.json` | no |
| `bwtidy folders apply` | Creates the folders and moves the items | yes |
| `bwtidy folders verify` | Proves that every item is still there and no credential changed | no |
| `bwtidy folders revert` | Moves every item back to the folder it came from | yes |
| `bwtidy rename plan` | Asks the local model for clean, unique names, writes `rename_plan.json` | no |
| `bwtidy fix` | Repairs bad names in the rename plan with fixed rules, no model | no |
| `bwtidy rename apply` | Writes the new names. Only the name field is changed | yes |
| `bwtidy rename revert` | Puts the old names back | yes |
| `bwtidy merge plan [--dns]` | Plans which duplicates to fold into one and which dead entries to trash | no |
| `bwtidy merge apply` | Merges, and moves the rest to the trash | yes |
| `bwtidy polish` | Checks the merge against its backup: every URL, TOTP seed and note still present | no |
| `bwtidy final plan` | Plans the last pass: sort what is left in Uncategorized, add missing URLs, convert non-logins to secure notes, drop empty folders | no |
| `bwtidy final apply` | Applies it | yes |
| `bwtidy restore [backup]` | Puts every item in a backup back as it was: out of the trash, overwritten in place, or created again | yes |
| `bwtidy clean` | Deletes the plans and backups in the current folder | no |

Every command that changes the vault, and `clean`, takes `--dry-run` (print the change, then stop) and `--yes` (do not ask). Without `--yes`, a run that is not at a terminal refuses.

The names from version 1.0 still work: `bwaudit.py`, `bwdupes.py`, `bwdead.py`, `bwrename.py`, `bwfix.py`, `bwmerge.py`, `bwpolish.py`, `bwfinal.py`, and `bwtidy.py plan|apply|verify|revert`.

## What happens to your secrets

**The session key.** `bw` reads `BW_SESSION` from the environment. bwtidy never passes it as an argument, prints it, or writes it to a file. `export BW_SESSION="$(bw unlock --raw)"` keeps the key out of your shell history too.

**Item data.** Items are sent to `bw` on standard input, not as arguments. If `bw` fails, the message names the step and the first line of `bw`'s own error, not the item.

**Files.** Everything bwtidy writes is readable by you alone (mode 0600), and `./backups` is closed to everyone else (mode 0700), whatever your umask is. It refuses to work in a folder other users can write to, and refuses a plan or backup that is a link or belongs to someone else.

| File | Holds |
| --- | --- |
| `plan.json`, `rename_plan.json`, `merge_plan.json`, `final_plan.json` | Item ids, names, folder names, the host and path of URLs, salted hashes. No password, TOTP seed or note |
| `fingerprint.json` | Salted hashes of each item's credentials, for `folders verify` |
| `cleanup.md` | Item names, usernames, hosts and the reason each is listed |
| `backups/backup-*.json` | **Whole items in clear text**: passwords, TOTP seeds, notes, everything. A merge backup also lists the ids it trashed as dead |

**Backups are the sensitive part.** They exist so that every apply can be undone, and they stay until you remove them. `bwtidy clean` lists them, asks, and deletes them. Deleting a file does not scrub it from an SSD or from a file system that keeps snapshots, so work on an encrypted disk and keep the folder out of anything that syncs or backs up to another machine.

**The model.** `folders plan`, `rename plan` and `final plan` send each item's id, name, username and hostname (for names, also the port and the start of the path) to the model. The model server must be on this machine: any address that is not loopback is refused, proxy settings are ignored, and redirects are not followed. Setting `BWTIDY_ALLOW_REMOTE_LLM=1` lifts the first rule, and then those fields go to the machine you named.

**The network.** bwtidy opens no connection of its own except to the local model, and, only when you pass `--dns`, one DNS lookup per domain in the vault through your resolver. `bw` talks to your Bitwarden or Vaultwarden server as it always does.

## The local model

Any server that speaks the OpenAI chat API with JSON-schema output will do.

| Setting | Meaning | Default |
| --- | --- | --- |
| `BWTIDY_MODEL_URL` | Where the server listens | `http://localhost:1234/v1`, LM Studio's default |
| `BWTIDY_MODEL` | Which model to use | The only one loaded. With several, bwtidy lists them and stops until you name one |

Ollama listens on `http://localhost:11434/v1` and llama.cpp's server on `http://localhost:8080/v1`. A model's answer is never applied directly: it is checked against the list of allowed folders, an item the model leaves out goes to Uncategorized, names are made unique and trimmed by fixed rules, and the result is a plan you read first.

## Configuration

Facts about your vault live in `./bwtidy.json`, or in the file `BWTIDY_CONFIG` points at. Every key is optional; an unknown key or a value of the wrong kind is refused. [`examples/bwtidy.example.json`](examples/bwtidy.example.json) is a complete example.

| Key | Meaning |
| --- | --- |
| `critical_folders` | Folders whose logins `audit` expects to have a second factor. Default: Financial, Email, Infrastructure, Government & Utilities |
| `folders` | The folders `folders plan` may sort into. Default: a built-in list of sixteen |
| `decommissioned` | Part of a name or host, in any letter case, and why that service is gone. `dead` lists the matches, `merge` trashes them |
| `dead_domains` | Domains you have confirmed dead. The only domains `merge` will trash. An entry that also has a website on another domain is kept |
| `dns_false_positives` | Domains whose lookup fails although the service is alive |
| `private_host` | The suffix of your private host names and the ports still served there. Entries on other ports are listed by `dead` |
| `add_url` | Item name and the URL to add when the login has none |
| `to_note` | Names of items that are not website logins, to convert to secure notes. The username, password, TOTP seed and URLs are written into the note. An entry with a passkey is left as it is |

## How it is tested

The tests run the real command line in subprocesses against a stand-in `bw` ([`tests/bin/bw`](tests/bin/bw)) that fails the run if a session key or item data ever appears in its arguments, a stand-in model server, and invented vaults. No test touches a real vault, a real `bw` or the network.

| Suite | Tests | What it covers | Command |
| --- | --- | --- | --- |
| `tests/test_reports.py` | 20 | Each check of `audit`, `dupes` and `dead` on the sample vault, and the config file | `python3 -m unittest discover -s tests -p test_reports.py` |
| `tests/test_changes.py` | 37 | Plan, dry run, apply and undo for `folders`, `rename`, `merge`, `final`, `restore` and `clean` | `python3 -m unittest discover -s tests -p test_changes.py` |
| `tests/test_safety.py` | 42 | Session key and item data never on a command line, in output or in a plan; file modes and links; refusals for a locked vault, no session, a changed or deleted item, an edited plan, no terminal; the model's limits; no network use; organisation items | `python3 -m unittest discover -s tests -p test_safety.py` |
| `tests/test_exports.py` | 15 | Individual and organisation exports with every item type; clear messages for encrypted, `.csv` and `.zip` files | `python3 -m unittest discover -s tests -p test_exports.py` |
| `tests/test_cli.py` | 13 | The one entry point, the 1.0 names, backups written by 1.0, and `--demo` | `python3 -m unittest discover -s tests -p test_cli.py` |
| `tests/test_units.py` | 24 | Domain and URL handling, matching, naming rules and private file writing | `python3 -m unittest discover -s tests -p test_units.py` |
| `tests/test_decisions.py` | 64 | The exact result of every rule: what is weak, stale, dead or a duplicate, which entry survives a merge, what a name becomes | `python3 -m unittest discover -s tests -p test_decisions.py` |
| `tests/test_details.py` | 38 | Boundaries, the wording of refusals, and long lists | `python3 -m unittest discover -s tests -p test_details.py` |
| `tests/test_plans.py` | 14 | Every field of every plan file, what the model is asked, and the DNS steps with an invented resolver | `python3 -m unittest discover -s tests -p test_plans.py` |
| `tests/test_files.py` | 32 | Plans, backups and `clean` on disk: permissions, names, refusals, and the question before a change | `python3 -m unittest discover -s tests -p test_files.py` |
| `tests/test_client.py` | 7 | How `bw` is called, and what is shown when it fails | `python3 -m unittest discover -s tests -p test_client.py` |
| `tests/test_transcript.py` | 5 | One pass through every command, compared word for word | `python3 -m unittest discover -s tests -p test_transcript.py` |

One command runs all 311 tests, byte-compiles every file and runs the linter, which is everything CI runs:

```console
$ make verify
```

It needs `make` and either `ruff` or `uv` for the lint step. CI runs it on Ubuntu with Python 3.11 and 3.15 and on macOS with Python 3.15.

`make mutation` checks the tests themselves: it changes the code one small step at a time and counts the changes a test notices. That is 4,978 of 5,045, and [docs/mutation-testing.md](docs/mutation-testing.md) gives the reason for each one that is left.

## Limits

- **Platforms.** Linux and macOS, Python 3.11 or newer. The suite was run by hand on Linux (x86_64) with Python 3.11 and 3.14. macOS (Apple silicon) is run by CI only; the badge at the top shows whether it passes. Windows is not supported, because the private-file guarantees rely on POSIX permissions.
- **`bw` is a stand-in in the tests.** The suite does not run the real client. bwtidy uses only `bw status`, `list`, `create`, `edit`, `delete`, `restore` and `sync` as the Bitwarden CLI documents them. If a `bw` step fails, bwtidy stops and names the backup to restore from.
- **Model servers are a stand-in in the tests too.** LM Studio, Ollama and llama.cpp are named because they offer the API bwtidy calls; none of them is part of the test run. Models differ, which is why their answers only ever become a plan.
- **Exports.** Only the unencrypted `.json` export is read, individual or organisation. Encrypted exports, `.csv` and `.zip` are refused with a message that says what to do. An export feeds the three reports; changing a vault needs `bw`. The test fixtures are built to Bitwarden's documented export layout, not taken from real vaults.
- **Item types.** Logins get every check. Cards, identities, secure notes and SSH keys are counted, sorted into folders and renamed, and have no checks of their own.
- **Domains.** Sites are grouped by a built-in list of two-part suffixes such as `co.uk`, not the full Public Suffix List. An unusual suffix can put two sites in one group in a report. A merge also needs the same user and the same password.
- **Weak passwords.** Judged by length and character classes only. There is no dictionary or breach lookup, because that would mean sending something somewhere.
- **The trash empties itself.** Bitwarden deletes trashed items after 30 days. After that the undo is your backup, and an item restored from a backup is created again with a new id and without its attachments.
- **`--demo` needs a checkout**, because the sample vault and the stand-in `bw` live in the repository, not in the installed package.

## Security, changelog, licence

- Report a vulnerability privately: see [SECURITY.md](SECURITY.md).
- What changed in each version: [CHANGELOG.md](CHANGELOG.md).
- How to work on bwtidy: [CONTRIBUTING.md](CONTRIBUTING.md).
- Licence: [MIT](LICENSE).

Made by [Ali Husain](https://gallowforge.dev).
