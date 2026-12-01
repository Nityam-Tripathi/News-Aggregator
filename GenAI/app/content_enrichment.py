"""Bounded official-source article enrichment; never fetch arbitrary links."""
import logging
import re
from collections import deque
from html.parser import HTMLParser
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

import requests
from sqlalchemy import func
from .models import NewsArticle
from .embeddings import generate_embeddings

logger = logging.getLogger(__name__)
MAX_BYTES = 512 * 1024
MAX_CONTENT = 6000
MIN_CONTENT = 240
MAX_BATCH = 3
DAILY_CAP = 30
_lock = Lock()
_job_lock = Lock()
_attempts = deque()
_blocked_until = 0.0
VOID = {"area","base","br","col","embed","hr","img","input","link","meta","param","source","track","wbr"}
EXCLUDE = {"script","style","nav","header","footer","aside","form","button","svg","figure","table"}

def permitted_url(url):
    try:
        p = urlsplit(url)
        return (p.scheme == "https" and p.netloc == "www.federalreserve.gov"
                and not p.query and not p.fragment
                and re.fullmatch(r"/newsevents/pressreleases/[a-z]+\d{8}[a-z]?\.htm", p.path) is not None)
    except (ValueError, TypeError, AttributeError):
        return False

def normalize(text):
    return " ".join(text.split())

def bare_title(title):
    return normalize(title.removeprefix("Federal Reserve: ")).casefold()

class ReleaseParser(HTMLParser):
    """Extract paragraph text only within the explicit official article region."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.paragraphs = []
        self.current = None
        self.article_seen = False
        self.restricted = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        parent = self.stack[-1] if self.stack else ("", False, False)
        inside = parent[1] or attrs.get("id") == "article"
        excluded = parent[2] or tag in EXCLUDE or "hidden" in attrs or attrs.get("aria-hidden") == "true"
        if attrs.get("id") == "article":
            self.article_seen = True
        if tag == "p" and inside and not excluded:
            self._finish()
            self.current = []
        if tag == "br" and self.current is not None and inside and not excluded:
            self.current.append(" ")
        if tag not in VOID:
            self.stack.append((tag, inside, excluded))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_data(self, data):
        if self.stack and self.stack[-1][1] and not self.stack[-1][2]:
            if re.search(r"©|copyright|all rights reserved|reproduced with permission", data, re.I):
                self.restricted = True
            if self.current is not None:
                self.current.append(data)

    def _finish(self):
        if self.current is not None:
            paragraph = normalize("".join(self.current))
            if paragraph:
                self.paragraphs.append(paragraph)
            self.current = None

    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1, -1, -1):
            if self.stack[i][0] == tag:
                if any(x[0] == "p" for x in self.stack[i:]):
                    self._finish()
                del self.stack[i:]
                break

def extract_release(html, title):
    parser = ReleaseParser()
    parser.feed(html)
    parser.close()
    if not parser.article_seen or parser.restricted:
        return None
    parts = []
    size = 0
    for p in parser.paragraphs:
        if (p.casefold() == bare_title(title)
                or re.match(r"^(for (immediate release|release at|media inquiries)|last update|media contact|related content|attachment|share|for more information,? contact)", p, re.I)
                or re.search(r"[\w.+-]+@[\w.-]+\.[a-z]{2,}", p, re.I)):
            continue
        # Keep complete paragraphs; do not invent truncated facts.
        if size + len(p) + 2 > MAX_CONTENT:
            break
        parts.append(p)
        size += len(p) + 2
    result = "\n\n".join(parts)
    if len(result) < max(MIN_CONTENT, len(bare_title(title)) + 80):
        return None
    return result

def _reserve():
    with _lock:
        now = monotonic()
        while _attempts and _attempts[0] <= now - 86400:
            _attempts.popleft()
        if now < _blocked_until or len(_attempts) >= DAILY_CAP:
            return False
        _attempts.append(now)
        return True

def _backoff(seconds):
    global _blocked_until
    with _lock:
        _blocked_until = max(_blocked_until, monotonic() + seconds)

def fetch_release(url, title):
    if not permitted_url(url):
        return None, "disallowed_url"
    if not _reserve():
        return None, "budget_or_backoff"
    start = monotonic()
    try:
        with requests.get(url, timeout=(3, 5), stream=True, allow_redirects=False,
                          headers={"User-Agent": "InsightStream-education/2.1", "Accept": "text/html"}) as response:
            if response.status_code != 200:
                if response.status_code in (403, 429, 503):
                    _backoff(3600 if response.status_code == 429 else 900)
                return None, "http_" + str(response.status_code)
            if "text/html" not in response.headers.get("Content-Type", "").lower():
                return None, "non_html"
            body = bytearray()
            for chunk in response.iter_content(16384):
                body.extend(chunk)
                if len(body) > MAX_BYTES or monotonic() - start > 10:
                    return None, "response_limit"
        result = extract_release(bytes(body).decode("utf-8-sig"), title)
        return (result, "ok") if result else (None, "insufficient_or_restricted_content")
    except (requests.RequestException, ValueError, UnicodeError):
        return None, "request_or_parse_failed"

def enrich_stored_articles(db, after_id=0, limit=MAX_BATCH):
    """Admin-only pilot: upgrade short existing rows in place; never insert rows."""
    if not 1 <= limit <= MAX_BATCH or after_id < 0:
        raise ValueError("Invalid enrichment batch")
    if not _job_lock.acquire(blocking=False):
        return {"status":"busy","scanned":0,"updated":0,"next_after_id":after_id,"results":[]}
    try:
        rows = db.query(NewsArticle.id, NewsArticle.title, NewsArticle.content, NewsArticle.url).filter(
            NewsArticle.id > after_id,
            NewsArticle.url.like("https://www.federalreserve.gov/newsevents/pressreleases/%"),
            func.length(func.coalesce(NewsArticle.content, "")) < MIN_CONTENT,
        ).order_by(NewsArticle.id).limit(limit).all()
        candidates = [tuple(row) for row in rows]
        # Release the read transaction before network requests.
        db.rollback()
        stats = {"status":"complete","scanned":len(candidates),"updated":0,
                 "next_after_id":candidates[-1][0] if candidates else after_id,"results":[]}
        pending = []
        for ident, title, old, url in candidates:
            result, reason = fetch_release(url, title)
            if not result:
                stats["results"].append({"id":ident,"status":reason})
            else:
                pending.append((ident,title,old,url,result))
        if not pending:
            return stats
        try:
            vectors = generate_embeddings([title+". "+content for _,title,_,_,content in pending])
            if len(vectors) != len(pending):
                raise ValueError("Unexpected embedding count")
        except Exception:
            stats["results"].extend({"id":row[0],"status":"embedding_failed"} for row in pending)
            return stats
        for (ident,title,old,url,content), vector in zip(pending,vectors):
            # Compare-and-set avoids clobbering concurrent edits. Generated TSVECTOR
            # and vector index are maintained by PostgreSQL in the same transaction.
            count = db.query(NewsArticle).filter(
                NewsArticle.id == ident, NewsArticle.title == title,
                NewsArticle.content.is_not_distinct_from(old), NewsArticle.url == url,
            ).update({NewsArticle.content:content, NewsArticle.embedding:vector}, synchronize_session=False)
            stats["updated"] += count
            stats["results"].append({"id":ident,"status":"updated" if count else "changed_concurrently",
                                     "content_length":len(content)})
        db.commit()
        return stats
    except Exception:
        db.rollback()
        raise
    finally:
        _job_lock.release()
