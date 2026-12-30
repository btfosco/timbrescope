"""Whether a newer Timbrescope has been released: asked of GitHub once, in the background, as the app opens with its window
(Controller.look_for_release). The app only says so, with a link; it downloads and installs nothing.

One plain GET of the public API for the latest release. It carries the app's name and version as its User-Agent, and nothing
else of the app's, its settings' or its projects'. HOST and REPOSITORY are the one place that names where it goes: an answer
that sends the question on to another address is no answer. A draft or a pre-release is not offered, and the link shown is
made here from the release's tag, never taken from the answer.

TIMBRESCOPE_UPDATE_CHECK=off turns it off, whatever the preference says. An address on this Mac (http://127.0.0.1:PORT) is
asked in GitHub's place: the test suite's stand-in, and the installer check's. Any other value turns it off too: a typing
mistake never becomes a request. Under pytest GitHub is never the one asked, whatever the variable says."""
from __future__ import annotations

import json
import os
import re
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

from . import APP_NAME, APP_VERSION

HOST = "https://api.github.com"
REPOSITORY = "btfosco/timbrescope"
PAGES = f"https://github.com/{REPOSITORY}/releases"
CHECK_ENV = "TIMBRESCOPE_UPDATE_CHECK"
LIMIT_S = 5.0                   # the whole question, from the look-up of the host's name to the last byte read
MOST_BYTES = 2 * 2 ** 20        # an answer longer than this isn't read: a release's is a few kB
CERTIFICATES = Path("/etc/ssl/cert.pem")        # macOS's own list, for a Python whose own is not on this Mac


class NoAnswer(Exception):
    """Why nothing is known of a newer release, in words for the log."""


def stand_in() -> Optional[str]:
    """The address on this Mac that is asked in GitHub's place, or None."""
    asked = os.environ.get(CHECK_ENV, "").strip()
    try:
        u = urllib.parse.urlsplit(asked)
        return asked.rstrip("/") if u.scheme == "http" and u.hostname == "127.0.0.1" and u.username is None else None
    except ValueError:
        return None


def host() -> Optional[str]:
    """Who is asked: GitHub, the stand-in, or None where the check is turned off (and under pytest without a stand-in)."""
    if os.environ.get(CHECK_ENV, "").strip():
        return stand_in()
    return None if "pytest" in sys.modules or "PYTEST_CURRENT_TEST" in os.environ else HOST


def numbers(version) -> Optional[tuple]:
    """A version as numbers, so that 0.100.0 is newer than 0.99.0: "0.76.0" or "v0.76.0"; None for anything else."""
    m = re.fullmatch(r"v?([0-9]{1,6})\.([0-9]{1,6})(?:\.([0-9]{1,6}))?", version) if isinstance(version, str) else None
    return tuple(int(x or 0) for x in m.groups()) if m else None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """No redirect is followed, not even on the same host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise NoAnswer(f"the answer sent the question to another address (HTTP {code})")


def _certificates() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if ssl.get_default_verify_paths().cafile is None and CERTIFICATES.is_file():
        ctx.load_verify_locations(CERTIFICATES)
    return ctx


def ask(base: str, limit: float = LIMIT_S) -> dict:
    """The latest release, as `base` answers: {version, url}. NoAnswer, with the cause, where there is none to be had. After
    `limit` seconds in all it is given up: the thread that asks may still wait for a name or a connection, which nothing can
    cut short, and what it brings then is dropped."""
    got: dict = {}

    def go():
        try:
            got["is"] = _ask(base, limit)
        except Exception as e:                                   # noqa: BLE001  (raised again where it was asked for)
            got["error"] = e
    t = threading.Thread(target=go, name="qa403-new-release-ask", daemon=True)
    t.start()
    t.join(limit)
    out = dict(got)                                              # (what comes later is not looked at)
    if "is" in out:
        return out["is"]
    raise out.get("error") or NoAnswer(f"no whole answer within {limit:g} s")


def _ask(base: str, limit: float) -> dict:
    until = time.monotonic() + limit
    handlers = [_NoRedirect()]
    if base.startswith("https:"):
        handlers.append(urllib.request.HTTPSHandler(context=_certificates()))
    if base != HOST:
        handlers.append(urllib.request.ProxyHandler({}))         # (a stand-in is on this Mac: no proxy is asked for it)
    req = urllib.request.Request(f"{base}/repos/{REPOSITORY}/releases/latest", headers={"User-Agent": f"{APP_NAME}/{APP_VERSION}"})
    try:
        with urllib.request.build_opener(*handlers).open(req, timeout=limit) as r:
            raw = b""
            while True:
                part = r.read1(65536)
                raw += part
                if not part:
                    break
                if len(raw) > MOST_BYTES:
                    raise NoAnswer("the answer is too long")
                if time.monotonic() > until:
                    raise NoAnswer(f"no whole answer within {limit:g} s")
        said = json.loads(raw)
    except urllib.error.HTTPError as e:
        raise NoAnswer("no release is published there (HTTP 404)" if e.code == 404 else f"HTTP {e.code}") from None
    except NoAnswer:
        raise
    except (OSError, ValueError, RecursionError) as e:           # (no network, no name, no certificate, no JSON)
        raise NoAnswer(f"{type(e).__name__}: {getattr(e, 'reason', None) or e}"[:300]) from None
    except Exception as e:                                       # noqa: BLE001  (http.client's own: a broken answer)
        raise NoAnswer(f"{type(e).__name__}: {e}"[:300]) from None
    tag = said.get("tag_name") if isinstance(said, dict) else None
    if numbers(tag) is None:
        raise NoAnswer("the answer names no version")
    if said.get("draft") or said.get("prerelease"):
        raise NoAnswer(f"{tag} is not a finished release")
    return {"version": tag.lstrip("v"), "url": f"{PAGES}/tag/{tag}"}       # (numbers() has checked every character of the tag)


def newer(found: dict, have: str = APP_VERSION) -> Optional[dict]:
    """GET /state's newRelease: {version, url, have} where the release found is newer than `have`, else None."""
    a, b = numbers(found["version"]), numbers(have)
    return {"version": found["version"], "url": found["url"], "have": have} if a and b and a > b else None
