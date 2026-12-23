"""
The only module that talks to the model.

The model is a local one, served by LM Studio, Ollama, llama.cpp or anything
else that speaks the OpenAI chat-completions API with JSON-schema output. It
is asked two things: which folder an item belongs in, and what a clean name
for it would be. It is sent an item's id, name, username and hostname (plus
port and a short path for names), never a password, TOTP seed, note or custom
field.

Because even that metadata is private, the endpoint must be a loopback
address. Requests ignore proxy settings from the environment and do not
follow redirects, so they cannot be carried anywhere else.

    BWTIDY_MODEL_URL   default http://localhost:1234/v1 (LM Studio's own default)
    BWTIDY_MODEL       which model to use; needed only if the server has several

LMSTUDIO_URL and LMSTUDIO_MODEL, the names used by version 1.0, still work.
"""

import ipaddress
import json
import os
import sys
import urllib.request
from urllib.parse import urlparse

DEFAULT_URL = "http://localhost:1234/v1"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


_chosen = None


def model_id():
    """The model in use: the one named in the environment, or the only one
    the server offers."""
    return (os.environ.get("BWTIDY_MODEL") or os.environ.get("LMSTUDIO_MODEL")
            or _chosen or "")


def endpoint():
    """The model server's URL. Anything other than a loopback address is refused
    unless BWTIDY_ALLOW_REMOTE_LLM=1 is set explicitly."""
    url = (os.environ.get("BWTIDY_MODEL_URL") or os.environ.get("LMSTUDIO_URL")
           or DEFAULT_URL).rstrip("/")
    host = (urlparse(url).hostname or "").lower()
    loopback = host == "localhost"
    if not loopback:
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = False
    if not loopback and os.environ.get("BWTIDY_ALLOW_REMOTE_LLM") != "1":
        sys.exit(f"Refusing to send vault metadata to {url}: not a loopback "
                 "address. Set BWTIDY_ALLOW_REMOTE_LLM=1 if that host is yours.")
    return url


def require_model():
    """Exit unless the server is up and the model to use is known and loaded."""
    global _chosen
    url, want = endpoint(), model_id()
    try:
        with _OPENER.open(f"{url}/models", timeout=10) as r:
            ids = [m["id"] for m in json.load(r)["data"]]
    except (OSError, ValueError, KeyError, TypeError) as e:
        sys.exit(f"Cannot reach a model server at {url} ({type(e).__name__}).\n"
                 "Start the local server of LM Studio, Ollama or llama.cpp, and set "
                 "BWTIDY_MODEL_URL if it is not on that address.")
    if not ids:
        sys.exit(f"The server at {url} has no model loaded. Load one first.")
    if not want:
        if len(ids) > 1:
            sys.exit(f"The server at {url} offers {len(ids)} models:\n  "
                     + "\n  ".join(ids) + "\nPick one: export BWTIDY_MODEL=<name>")
        _chosen = ids[0]
    elif want not in ids:
        sys.exit(f"Model {want} is not available at {url}. Available:\n  "
                 + "\n  ".join(ids))


def ask(schema_name, schema, system, user, timeout=600):
    """One chat completion whose reply must match `schema`. Returns the parsed reply."""
    payload = {
        "model": model_id(), "temperature": 0, "top_p": 1, "max_tokens": 4096,
        "response_format": {"type": "json_schema", "json_schema": {
            "name": schema_name, "strict": True, "schema": schema}},
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
    }
    req = urllib.request.Request(f"{endpoint()}/chat/completions",
                                 data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    with _OPENER.open(req, timeout=timeout) as r:
        body = json.load(r)
    text = body["choices"][0]["message"]["content"].strip()
    if text.startswith("```"):
        text = text.split("```")[1].removeprefix("json").strip()
    return json.loads(text)
