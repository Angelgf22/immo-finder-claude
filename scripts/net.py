"""Small HTTP helper for the free public APIs used by immo-finder (Nominatim, Overpass, Transitous).

- JSON only, standard library only.
- Every response is cached on disk (keyed by URL + body), so repeated runs cost nothing.
- Per-host minimum interval between requests, so we stay far below each service's limits.
- Identifying User-Agent, as the OpenStreetMap and Transitous policies require. It never contains
  personal data; it names the project and its public repository.
"""
from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

VERSION = "0.1.0"
# Set to the public repository URL once the project is published. Transitous requires a contact
# (website or e-mail) in the User-Agent, so the Transitous provider stays disabled while this is empty.
PROJECT_URL = "https://github.com/angelgf22/immo-finder-claude"  # contact for API operators (Transitous policy)
USER_AGENT = f"immo-finder/{VERSION} (Claude Code plugin{'; ' + PROJECT_URL if PROJECT_URL else ''})"

MIN_INTERVAL = {  # seconds between requests to the same host
    "nominatim.openstreetmap.org": 1.1,  # policy: max 1 request/second
    "overpass-api.de": 1.0,
    "overpass.kumi.systems": 1.0,
    "api.transitous.org": 1.0,  # finalists only (≤ 30 per run); policy: keep well under 720 plans a day
}
_last_call: dict = {}


class HttpError(Exception):
    def __init__(self, status: Optional[int], message: str):
        super().__init__(message)
        self.status = status


def _cache_path(cache_dir: Optional[Path], url: str, body: Optional[str]) -> Optional[Path]:
    if not cache_dir:
        return None
    key = hashlib.sha1((url + "\n" + (body or "")).encode("utf-8")).hexdigest()
    return Path(cache_dir) / f"{key}.json"


def get_json(url: str, params: Optional[dict] = None, *, data: Optional[dict] = None,
             cache_dir: Optional[Path] = None, timeout: float = 30) -> object:
    """GET (or POST form `data`) and return parsed JSON. Raises HttpError on failure."""
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    body = urllib.parse.urlencode(data) if data else None
    cached = _cache_path(cache_dir, url, body)
    if cached and cached.exists():
        return json.loads(cached.read_text(encoding="utf-8"))

    host = urllib.parse.urlparse(url).hostname or ""
    wait = MIN_INTERVAL.get(host, 1.0) - (time.monotonic() - _last_call.get(host, -1e9))
    if wait > 0:
        time.sleep(wait)
    request = urllib.request.Request(
        url, data=body.encode("utf-8") if body else None,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise HttpError(exc.code, f"{host}: HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise HttpError(None, f"{host}: {exc}") from None
    finally:
        _last_call[host] = time.monotonic()

    if cached:
        cached.parent.mkdir(parents=True, exist_ok=True)
        cached.write_text(json.dumps(payload), encoding="utf-8")
    return payload
