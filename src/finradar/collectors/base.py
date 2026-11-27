"""Collector interface, the RawItem model and a polite HTTP client."""

from __future__ import annotations

import time
import urllib.robotparser
from datetime import datetime
from typing import Literal, Protocol
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel

from finradar.config import Settings, SourceConfig

ItemKind = Literal["release", "news", "page"]


class RawItem(BaseModel):
    """One observed item from a source: an app version, a news entry or a page snapshot."""

    item_key: str            # stable id inside the source: version, guid, "page"
    kind: ItemKind
    title: str
    content: str
    url: str | None = None
    published_at: datetime | None = None


class Collector(Protocol):
    def __call__(self, source: SourceConfig, http: PoliteHttp) -> list[RawItem]: ...


class RobotsDisallowed(Exception):
    pass


class PoliteHttp:
    """httpx wrapper: identifies itself, honours robots.txt, rate-limits per host, retries."""

    def __init__(self, settings: Settings, client: httpx.Client | None = None):
        self.settings = settings
        self.client = client or httpx.Client(
            headers={"User-Agent": settings.user_agent, "Accept-Language": "uk,en;q=0.8"},
            timeout=settings.request_timeout_s,
            follow_redirects=True,
        )
        self._last_hit: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}

    def _throttle(self, host: str) -> None:
        wait = self.settings.request_delay_s - (time.monotonic() - self._last_hit.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        self._last_hit[host] = time.monotonic()

    def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        base = f"{parts.scheme}://{parts.netloc}"
        if base not in self._robots:
            rp: urllib.robotparser.RobotFileParser | None = urllib.robotparser.RobotFileParser()
            try:
                resp = self.client.get(f"{base}/robots.txt")
                if resp.status_code >= 400:
                    rp = None  # no robots.txt -> allowed
                else:
                    rp.parse(resp.text.splitlines())
            except httpx.HTTPError:
                rp = None
            self._robots[base] = rp
        rp = self._robots[base]
        return rp is None or rp.can_fetch(self.settings.user_agent, url)

    def get(self, url: str, *, check_robots: bool = False, **kwargs) -> httpx.Response:
        if check_robots and not self.allowed(url):
            raise RobotsDisallowed(url)
        host = urlsplit(url).netloc
        last_exc: Exception | None = None
        for attempt in range(3):
            self._throttle(host)
            try:
                resp = self.client.get(url, **kwargs)
                if resp.status_code in (429, 500, 502, 503, 504):
                    raise httpx.HTTPStatusError("retryable", request=resp.request, response=resp)
                resp.raise_for_status()
                return resp
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                last_exc = exc
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code < 429:
                    raise
                time.sleep(2**attempt)
        assert last_exc is not None
        raise last_exc

    def close(self) -> None:
        self.client.close()
