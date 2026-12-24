"""
Shared test harness. Every test runs the real command line in a private
temporary folder, against a copy of examples/sample-vault.json, through the
fake `bw` in tests/bin and the stand-in model in tests/fake_lmstudio.py.
No real vault, no network beyond 127.0.0.1.

With BWTIDY_TESTS_IN_PROCESS=1, which `make mutation` sets, the command line
and the fake `bw` run inside the test process instead of one process each.
The assertions are the same. It is faster, and the mutation tool can see which
functions each test reaches.
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import pty
import shutil
import subprocess
import sys
import tempfile
import traceback
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)
import fake_lmstudio  # noqa: E402

SAMPLE = os.path.join(ROOT, "examples", "sample-vault.json")
CONFIG = os.path.join(ROOT, "examples", "bwtidy.example.json")
SESSION = "fake-session-key-5f1c9e"
VOLATILE = {"revisionDate", "deletedDate"}


def stable(item):
    """An item without the fields the server rewrites on every save."""
    return {k: v for k, v in item.items() if k not in VOLATILE}


def sample_secrets():
    """Every password, TOTP seed and note in the sample vault."""
    with open(SAMPLE) as f:
        items = json.load(f)["items"]
    out = [i["notes"] for i in items if i.get("notes")]
    for i in items:
        login = i.get("login") or {}
        out += [v for v in (login.get("password"), login.get("totp")) if v]
    return out


def fixture(name):
    return os.path.join(HERE, "fixtures", name)


ORG = "0b5e7a10-0000-4000-8000-00000000aaaa"


def add_every_type_and_an_organisation(state):
    """Add a card, an identity, an SSH key, a passkey login and a secure note
    to the fake vault, and two logins that belong to an organisation, one of
    them an exact copy of a personal login."""
    with open(fixture("export-individual.json")) as f:
        extra = [i for i in json.load(f)["items"]
                 if i["type"] != 1 or i["name"] == "Passkey only"]
    for it in extra:
        it.update(object="item", folderId=None)
    twin = json.loads(json.dumps(state["items"][0]))            # github.com
    twin.update(id="org-twin", name="github.com (team)", organizationId=ORG,
                collectionIds=["c1"])
    stale = json.loads(json.dumps(state["items"][9]))           # Old Webhost
    stale.update(id="org-webhost", name="Old Webhost (team)", organizationId=ORG,
                 collectionIds=["c1"])
    state["items"] += [*extra, twin, stale]


# One pass through every command, in the order the README gives.
FULL_PASS = [
    ("audit",), ("dupes",), ("dead",),
    ("folders", "plan"), ("folders", "apply", "--dry-run"), ("folders", "apply", "--yes"),
    ("folders", "verify"), ("folders", "revert", "--yes"),
    ("rename", "plan"), ("fix", "--dry-run"), ("fix",), ("rename", "apply", "--yes"),
    ("rename", "revert", "--yes"),
    ("merge", "plan"), ("merge", "apply", "--dry-run"), ("merge", "apply", "--yes"),
    ("polish",), ("restore", "--yes"),
    ("final", "plan"), ("final", "apply", "--yes"), ("restore", "--yes"),
]


IN_PROCESS = os.environ.get("BWTIDY_TESTS_IN_PROCESS") == "1"
FAKE_BW = os.path.join(HERE, "bin", "bw")


def _outcome(run, *args):
    """What the interpreter would make of run(*args): the exit status, with a
    message given to sys.exit, or a traceback, printed on stderr."""
    try:
        code = run(*args)
    except SystemExit as e:
        code = e.code
    except Exception:
        traceback.print_exc()
        return 1
    if code is None or isinstance(code, int):
        return code or 0
    print(code, file=sys.stderr)
    return 1


def _fake_bw():
    loader = importlib.machinery.SourceFileLoader("fake_bw", FAKE_BW)
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("fake_bw", loader))
    loader.exec_module(module)
    return module


def bw_in_process(command, *, input, stdin, capture_output, text):
    """Stands in for subprocess.run in bwtidy/vault.py. It can only ever run
    the fake client, whatever `bw` is on PATH. It takes exactly the arguments
    vault.py must give: without input, bw must not inherit the terminal."""
    if not (capture_output and text and (stdin is None) == (input is not None)):
        raise AssertionError("bw would share the terminal, or its output would be lost")
    if command[0] == "bw":
        if shutil.which("bw") != FAKE_BW:
            raise FileNotFoundError("bw")
        arguments = command[1:]
    elif command[:2] == [sys.executable, FAKE_BW]:
        arguments = command[2:]
    else:
        raise AssertionError(f"not the fake bw: {command[:2]}")
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.object(sys, "argv", [FAKE_BW, *arguments]), \
            mock.patch.object(sys, "stdin", io.StringIO(input or "")), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = _outcome(_fake_bw().main)
    return subprocess.CompletedProcess(command, code, out.getvalue(), err.getvalue())


def bwtidy_in_process(args, cwd, env, stdin):
    """`python3 bwtidy.py <args>`, in this process, leaving nothing behind."""
    from bwtidy import cli, model, vault
    out, err = io.StringIO(), io.StringIO()
    old_cwd, old_umask, old_path = os.getcwd(), os.umask(0), list(sys.path)
    os.umask(old_umask)
    terminal = open(os.devnull if stdin == subprocess.DEVNULL else os.dup(stdin))
    fake = types.SimpleNamespace(run=bw_in_process, DEVNULL=subprocess.DEVNULL)
    try:
        os.chdir(cwd)
        with terminal, mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(vault, "subprocess", fake), \
                mock.patch.object(vault, "COMMAND", vault.COMMAND), \
                mock.patch.object(vault, "EXPORT", None), \
                mock.patch.object(model, "_chosen", None), \
                mock.patch.object(sys, "stdin", terminal), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = _outcome(cli.main, list(args))
    finally:
        os.chdir(old_cwd)
        os.umask(old_umask)
        sys.path[:] = old_path
    return subprocess.CompletedProcess(args, code, out.getvalue(), err.getvalue())


class Sandbox(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server, cls.llm_url = fake_lmstudio.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="bwtidy-test-")
        self.vault = os.path.join(self.dir, "vault.json")
        self.bw_log = os.path.join(self.dir, "bw-calls.log")
        shutil.copy(SAMPLE, self.vault)
        self.env = dict(os.environ,
                        PATH=os.path.join(HERE, "bin") + os.pathsep + os.environ["PATH"],
                        BW_SESSION=SESSION,
                        BW_FAKE_VAULT=self.vault,
                        BW_FAKE_LOG=self.bw_log,
                        # Were a real client ever started, it would find no account here.
                        BITWARDENCLI_APPDATA_DIR=self.dir,
                        BWTIDY_CONFIG=CONFIG,
                        BWTIDY_MODEL_URL=self.llm_url)
        for name in ("BWTIDY_ALLOW_REMOTE_LLM", "BW_FAKE_STATUS", "BW_FAKE_FAIL",
                     "BWTIDY_MODEL", "LMSTUDIO_URL", "LMSTUDIO_MODEL",
                     "http_proxy", "HTTP_PROXY", "no_proxy", "NO_PROXY"):
            self.env.pop(name, None)

    def tearDown(self):
        shutil.rmtree(self.dir)

    # ---- running the tool ---------------------------------------------------

    def bwtidy(self, *args, ok=True, env=None, script="bwtidy.py", stdin=subprocess.DEVNULL):
        """Run `python3 bwtidy.py <args>` in the sandbox. Returns stdout + stderr."""
        env = env or self.env
        if IN_PROCESS and script == "bwtidy.py" and "PYTHONPATH" not in env:
            p = bwtidy_in_process(args, self.dir, env, stdin)
        else:
            p = subprocess.run([sys.executable, os.path.join(ROOT, script), *args],
                               cwd=self.dir, env=env, stdin=stdin,
                               capture_output=True, text=True, timeout=60)
        self.code = p.returncode
        if ok:
            self.assertEqual(p.returncode, 0, f"{script} {args}\n{p.stdout}\n{p.stderr}")
        elif ok is False:
            self.assertNotEqual(p.returncode, 0, f"{script} {args} should fail\n{p.stdout}")
        return p.stdout + p.stderr

    def at_terminal(self, *args, answer):
        """Run a command with a terminal on stdin and type `answer` at it."""
        master, slave = pty.openpty()
        try:
            os.write(master, (answer + "\n").encode())
            return self.bwtidy(*args, ok=None, stdin=slave)
        finally:
            os.close(master)
            os.close(slave)

    def full_pass(self, env=None):
        """Run every command once. Returns everything they printed."""
        return "\n".join(self.bwtidy(*step, env=env) for step in FULL_PASS)

    # ---- looking at the fake vault -----------------------------------------

    def state(self):
        with open(self.vault) as f:
            return json.load(f)

    def live(self):
        """{id: item} of everything not in the trash."""
        return {i["id"]: i for i in self.state()["items"] if not i.get("deletedDate")}

    def snapshot(self):
        return {i: stable(it) for i, it in self.live().items()}

    def by_name(self):
        return {it["name"]: it for it in self.live().values()}

    def folder_names(self):
        return {f["id"]: f["name"] for f in self.state()["folders"]}

    def edit_vault(self, change):
        """Change the fake vault behind bwtidy's back, as another client would."""
        state = self.state()
        change(state)
        with open(self.vault, "w") as f:
            json.dump(state, f)

    def bw_calls(self):
        """The argument list of every `bw` call bwtidy has made so far."""
        if not os.path.exists(self.bw_log):
            return []
        with open(self.bw_log) as f:
            return [json.loads(line) for line in f]

    def writes(self):
        """The `bw` calls that change the vault."""
        return [c for c in self.bw_calls() if c[0] in ("create", "edit", "delete", "restore")]

    def path(self, *parts):
        return os.path.join(self.dir, *parts)

    def read(self, *parts):
        with open(self.path(*parts)) as f:
            return f.read()
