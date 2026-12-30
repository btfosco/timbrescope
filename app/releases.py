"""Whether a newer Timbrescope has been released: asked of GitHub once, in the background, as the app opens with its window
(Controller.look_for_release). The app only says so, with a link; it downloads and installs nothing.

One plain GET of the public API for the latest release. It carries the app's name and version as its User-Agent, and nothing
else of the app's, its settings' or its projects'. HOST and REPOSITORY are the one place that names where it goes.

TIMBRESCOPE_UPDATE_CHECK=off turns it off, whatever the preference says. An address on this Mac (http://127.0.0.1:PORT) is
asked in GitHub's place: the test suite's stand-in, and the installer check's. Any other value turns it off too: a typing
mistake never becomes a request."""
from __future__ import annotations

import json
import os
import re
import ssl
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
LIMIT_S = 5.0                   # the whole question, from the first byte sent to the last one read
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
    """Who is asked: GitHub, the stand-in, or None where the check is turned off."""
    return stand_in() if os.environ.get(CHECK_ENV, "").strip() else HOST


def numbers(version) -> Optional[tuple]:
    """A version as numbers, so that 0.100.0 is newer than 0.99.0: "0.76.0" or "v0.76.0"; None for anything else."""
    m = re.fullmatch(r"v?([0-9]{1,6})\.([0-9]{1,6})(?:\.([0-9]{1,6}))?", version.strip()) if isinstance(version, str) else None
    return tuple(int(x or 0) for x in m.groups()) if m else None


class _SameHost(urllib.request.HTTPRedirectHandler):
    """A redirect is followed on the host that was asked, and nowhere else."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl)[:2] != urllib.parse.urlsplit(req.full_url)[:2]:
            raise NoAnswer("the answer sent the question to another host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _certificates() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if ssl.get_default_verify_paths().cafile is None and CERTIFICATES.is_file():
        ctx.load_verify_locations(CERTIFICATES)
    return ctx


def ask(base: str, limit: float = LIMIT_S) -> dict:
    """The latest release, as `base` answers: {version, url}. NoAnswer, with the cause, where there is none to be had."""
    until = time.monotonic() + limit
    handlers = [_SameHost()]
    if base.startswith("https:"):
        handlers.append(urllib.request.HTTPSHandler(context=_certificates()))
    else:
        handlers.append(urllib.request.ProxyHandler({}))         # (the stand-in is on this Mac: no proxy is asked for it)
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
    if not isinstance(said, dict) or numbers(said.get("tag_name")) is None:
        raise NoAnswer("the answer names no version")
    # the page is opened in the person's browser: a page of this repository's releases, or their list
    url = said.get("html_url")
    ok = isinstance(url, str) and re.fullmatch(re.escape(PAGES) + r"/tag/[A-Za-z0-9._-]+", url)
    return {"version": said["tag_name"].strip().lstrip("v"), "url": url if ok else PAGES}


def newer(found: dict, have: str = APP_VERSION) -> Optional[dict]:
    """GET /state's newRelease: {version, url, have} where the release found is newer than `have`, else None."""
    a, b = numbers(found["version"]), numbers(have)
    return {"version": found["version"], "url": found["url"], "have": have} if a and b and a > b else None
