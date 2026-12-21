"""Shared plumbing: HTTP with retries, a small TTL cache, and tool errors.

Standard library only, so the server runs with a stock python3.
"""

from __future__ import annotations

import gzip
import json
import os
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "bibby-mcp/1.0 (+https://trybibby.com)"
DEFAULT_TIMEOUT = 25
MAX_RETRIES = 2


class ToolError(Exception):
    """An error that is safe and useful to show the model and the user."""


class HttpError(ToolError):
    def __init__(self, status: int, url: str, body: str = "") -> None:
        self.status = status
        self.url = url
        self.body = body
        detail = body.strip().replace("\n", " ")[:300]
        super().__init__(f"HTTP {status} from {url}" + (f": {detail}" if detail else ""))


_cache_lock = threading.Lock()
_cache: dict[str, tuple[float, object]] = {}
_host_last: dict[str, float] = {}
_host_lock = threading.Lock()
MIN_HOST_INTERVAL = 0.35  # be polite to public APIs


def cache_get(key: str):
    with _cache_lock:
        hit = _cache.get(key)
        if not hit:
            return None
        expires, value = hit
        if expires < time.time():
            _cache.pop(key, None)
            return None
        return value


def cache_put(key: str, value, ttl: float = 300.0) -> None:
    with _cache_lock:
        if len(_cache) > 512:
            _cache.clear()
        _cache[key] = (time.time() + ttl, value)


def _throttle(url: str) -> None:
    host = urllib.parse.urlsplit(url).netloc
    with _host_lock:
        last = _host_last.get(host, 0.0)
        wait = MIN_HOST_INTERVAL - (time.time() - last)
        if wait > 0:
            time.sleep(wait)
        _host_last[host] = time.time()


def request(
    url: str,
    *,
    method: str = "GET",
    headers: dict | None = None,
    data: bytes | None = None,
    timeout: int = DEFAULT_TIMEOUT,
    retries: int = MAX_RETRIES,
) -> tuple[int, dict, bytes]:
    """Return (status, headers, body). Retries 429/5xx and transient socket errors."""
    hdrs = {
        "User-Agent": USER_AGENT,
        "Accept-Encoding": "gzip",
    }
    if headers:
        hdrs.update(headers)
    attempt = 0
    while True:
        attempt += 1
        _throttle(url)
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read()
                if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                    body = gzip.decompress(body)
                return resp.status, dict(resp.headers), body
        except urllib.error.HTTPError as exc:
            body = b""
            try:
                body = exc.read()
                if (exc.headers or {}).get("Content-Encoding", "").lower() == "gzip":
                    body = gzip.decompress(body)
            except Exception:  # noqa: BLE001 - body is best effort
                pass
            status = exc.code
            if status in (429, 500, 502, 503, 504) and attempt <= retries:
                time.sleep(1.2 * attempt)
                continue
            raise HttpError(status, url, body.decode("utf-8", "replace")) from None
        except (urllib.error.URLError, socket.timeout, TimeoutError) as exc:
            if attempt <= retries:
                time.sleep(1.0 * attempt)
                continue
            raise ToolError(f"Network error reaching {url}: {exc}") from None


def get_json(url: str, headers: dict | None = None, timeout: int = DEFAULT_TIMEOUT):
    h = {"Accept": "application/json"}
    if headers:
        h.update(headers)
    status, _hdrs, body = request(url, headers=h, timeout=timeout)
    try:
        return json.loads(body.decode("utf-8", "replace"))
    except ValueError:
        raise ToolError(f"{url} did not return JSON") from None


def get_text(url: str, accept: str, headers: dict | None = None, timeout: int = DEFAULT_TIMEOUT) -> str:
    h = {"Accept": accept}
    if headers:
        h.update(headers)
    _status, _hdrs, body = request(url, headers=h, timeout=timeout)
    return body.decode("utf-8", "replace")


def env(name: str) -> str | None:
    value = os.environ.get(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


def q(value: str) -> str:
    return urllib.parse.quote_plus(str(value))


def median(values: list[float]) -> float | None:
    vals = sorted(float(v) for v in values if v is not None)
    if not vals:
        return None
    mid = len(vals) // 2
    if len(vals) % 2:
        return round(vals[mid], 2)
    return round((vals[mid - 1] + vals[mid]) / 2, 2)


def pct(part: int, total: int) -> float | None:
    if not total:
        return None
    return round(100.0 * part / total, 1)


def norm_title(text: str) -> str:
    keep = [c.lower() for c in str(text) if c.isalnum() or c.isspace()]
    return " ".join("".join(keep).split())


def label(kind: str, detail: str = "") -> dict:
    """Every number the tools return carries how it was produced."""
    out = {"kind": kind}
    if detail:
        out["detail"] = detail
    return out
