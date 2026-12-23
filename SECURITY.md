# Security policy

bwtidy handles a password vault, so a flaw here matters more than in most tools.

## Reporting a vulnerability

Write to **ali@gallowforge.dev**, or open a private report under the
repository's Security tab ("Report a vulnerability"). Please do not open a
public issue for a security problem.

Include the bwtidy version (`bwtidy --version`), your operating system and
Python version, and the steps to reproduce on an invented vault.
`python3 bwtidy.py --demo <command>` runs any command on the sample vault.
Never send real vault data, a session key, a backup or an export.

You will get an answer by email. A confirmed flaw is fixed in a new release
and described in the changelog, with credit to you if you want it.

## Supported versions

Only the latest release gets fixes.

## What counts

- A password, TOTP seed, note, custom field or session key that reaches a
  terminal, a log, a command line, a plan file, the model or the network.
- A file written with wider permissions than owner-only, or written through a
  link.
- A change to the vault that was not printed first, not confirmed, or not
  saved to a backup first.
- An apply that goes ahead although an item changed after the plan was made.
- A model request that leaves the machine without `BWTIDY_ALLOW_REMOTE_LLM=1`.
- A change to an item that belongs to an organisation.

## What is by design

- Backups in `./backups` hold whole items in clear text. That is what makes an
  undo possible. They are readable by you alone, and `bwtidy clean` deletes
  them.
- The session key is in the `BW_SESSION` environment variable while you work.
  That is how the Bitwarden CLI is used. Run `bw lock` and `unset BW_SESSION`
  when you are done.
- Another process running as your own user can read your files and your
  environment. bwtidy protects against other users of the machine, not against
  your own account being compromised.
- `--dns` sends one DNS query per domain in the vault to your resolver. It is
  off unless you ask for it.

## How the claims are checked

`tests/test_safety.py` holds a test for each point under "What counts". The
stand-in `bw` used by the tests fails the run if a session key or item data
appears in its arguments. `make verify` runs all of it.

bwtidy is an independent tool. It is not affiliated with or endorsed by
Bitwarden. A flaw in the Bitwarden clients or servers should be reported to
Bitwarden.
