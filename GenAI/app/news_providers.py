"""Optional news sources; only enable sources with suitable reuse permissions."""
import logging
import os
import re
from collections import deque
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

import requests

logger = logging.getLogger(__name__)
_lock = Lock()
_attempts = {"newsdata": deque(), "fed_rss": deque()}
_blocked = {"newsdata": 0.0, "fed_rss": 0.0}
# Conservative rolling process-local budgets, not account-wide quotas.
_limits = {"newsdata": 60, "fed_rss": 12}
FED_FEED = "https://www.federalreserve.gov/feeds/press_all.xml"
NEWSDATA_URL = "https://newsdata.io/api/1/latest"

def _reserve(provider):
    with _lock:
        now = monotonic()
        attempts = _attempts[provider]
        while attempts and attempts[0] <= now - 86400:
            attempts.popleft()
        if now < _blocked[provider] or len(attempts) >= _limits[provider]:
            return False
        attempts.append(now)
        return True

def _backoff(provider, seconds):
    with _lock:
        _blocked[provider] = max(_blocked[provider], monotonic() + seconds)

def _plain(value):
    if not isinstance(value, str):
        return ""
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", value)).split())

def _https_url(value, host=None):
    try:
        parts = urlsplit(value)
        return isinstance(value, str) and parts.scheme == "https" and bool(parts.hostname) and not parts.username and not parts.password and (host is None or parts.hostname == host)
    except (ValueError, TypeError, AttributeError):
        return False

def _timestamp(value, rfc=False, tz=None):
    try:
        dt = parsedate_to_datetime(value) if rfc else datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            if tz != "UTC":
                return None
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except (ValueError, TypeError, AttributeError, OverflowError):
        return None

def newsdata(query=None):
    # Standard license is personal/internal; public storage/RAG requires approval.
    if os.getenv("NEWSDATA_USE_AUTHORIZED", "false").lower() != "true":
        logger.warning("NewsData disabled: usage permission not confirmed")
        return []
    key = os.getenv("NEWSDATA_API_KEY")
    if not key or not _reserve("newsdata"):
        return []
    params = {"apikey": key, "language": "en"}
    if query:
        params["q"] = query[:100]
    else:
        params["category"] = "technology,business,science,health"
    try:
        # Never log URL, request/response payloads or exception messages with API keys.
        response = requests.get(NEWSDATA_URL, params=params, timeout=(3, 10), allow_redirects=False)
        if response.status_code != 200:
            logger.warning("NewsData HTTP status=%s", response.status_code)
            _backoff("newsdata", 3600 if response.status_code == 429 else 900)
            return []
        data = response.json()
        if not isinstance(data, dict) or data.get("status") != "success":
            logger.warning("NewsData returned unsuccessful response")
            _backoff("newsdata", 900)
            return []
        rows = data.get("results")
        if not isinstance(rows, list):
            return []
        articles = []
        for row in rows[:10]:
            if not isinstance(row, dict):
                continue
            title, description = _plain(row.get("title")), _plain(row.get("description"))
            url = row.get("link")
            date = _timestamp(row.get("pubDate"), tz=row.get("pubDateTZ"))
            if title and description and _https_url(url) and date:
                articles.append(dict(title=title, description=description, url=url,
                                     publishedAt=date, urlToImage=None))
        return articles
    except (requests.RequestException, ValueError, TypeError):
        logger.warning("NewsData request failed")
        _backoff("newsdata", 300)
        return []

def fed_rss(query=None):
    # Fixed official feed, text only, source links retained. No arbitrary URLs.
    if not _reserve("fed_rss"):
        return []
    try:
        with requests.get(FED_FEED, timeout=(3, 10), stream=True, allow_redirects=False) as response:
            if response.status_code != 200:
                logger.warning("Federal Reserve RSS HTTP status=%s", response.status_code)
                _backoff("fed_rss", 3600 if response.status_code == 429 else 300)
                return []
            body = bytearray()
            for chunk in response.iter_content(16384):
                body.extend(chunk)
                if len(body) > 512 * 1024:
                    raise ValueError("RSS response too large")
        # Reject DTD/entity declarations and non-UTF8 XML before parsing.
        xml = bytes(body).decode("utf-8-sig")
        if re.search(r"<!\s*(DOCTYPE|ENTITY)", xml, re.I):
            raise ValueError("Unsafe XML")
        root = ET.fromstring(xml)
        articles = []
        terms = set(re.findall(r"\w+", (query or "").casefold()))
        for item in root.findall("./channel/item")[:30]:
            title, description = _plain(item.findtext("title")), _plain(item.findtext("description"))
            url = item.findtext("link")
            date = _timestamp(item.findtext("pubDate"), rfc=True)
            if not (title and description and date and _https_url(url, "www.federalreserve.gov")):
                continue
            if terms and not terms.intersection(re.findall(r"\w+", (title+" "+description).casefold())):
                continue
            articles.append(dict(title="Federal Reserve: "+title, description=description,
                                 url=url, publishedAt=date, urlToImage=None))
        return articles
    except (requests.RequestException, ValueError, ET.ParseError):
        logger.warning("Federal Reserve RSS request or parsing failed")
        _backoff("fed_rss", 300)
        return []
