import logging
import os
import requests
from threading import Lock
from time import monotonic

_lock = Lock()
_blocked_until = 0.0
_attempts = []

from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger(__name__)

def _fetch(endpoint, params):
    global _blocked_until
    api_key = os.getenv("NEWS_API_KEY")
    if not api_key:
        logger.warning("NEWS_API_KEY is not configured")
        return []
    with _lock:
        now = monotonic()
        _attempts[:] = [t for t in _attempts if t > now - 86400]
        if now < _blocked_until or len(_attempts) >= 80:
            return []
        _attempts.append(now)
    try:
        response = requests.get(
            f"https://newsapi.org/v2/{endpoint}",
            params=params, headers={"X-Api-Key": api_key}, timeout=(3, 10)
        )
        if not response.ok:
            try:
                code = response.json().get("code", "unknown")
            except (ValueError, AttributeError):
                code = "unknown"
            safe_codes = {"apiKeyDisabled", "apiKeyExhausted", "apiKeyInvalid", "apiKeyMissing", "rateLimited", "parameterInvalid", "parametersMissing", "sourcesTooMany", "sourceDoesNotExist", "unexpectedError"}
            logger.warning("NewsAPI failure endpoint=%s status=%s code=%s", endpoint, response.status_code, code if isinstance(code, str) and code in safe_codes else "unknown")
            if response.status_code in (401, 403, 426, 429) or code in ("apiKeyExhausted", "rateLimited"):
                with _lock:
                    _blocked_until = max(_blocked_until, monotonic() + (3600 if response.status_code == 429 or code in ("apiKeyExhausted", "rateLimited") else 900))
            return []
        data = response.json()
        if data.get("status") != "ok":
            logger.warning("NewsAPI returned an unsuccessful response")
            return []
        articles = data.get("articles", [])
        return [a for a in articles if isinstance(a, dict)] if isinstance(articles, list) else []
    except (requests.RequestException, ValueError, AttributeError) as exc:
        logger.warning("NewsAPI request failed endpoint=%s type=%s", endpoint, type(exc).__name__)
        return []

def _legacy_news():
    articles = []
    for category in ("technology", "business", "science", "health"):
        articles.extend(_fetch("top-headlines", {"country": "us", "category": category, "pageSize": 20}))
    for keyword in ("artificial intelligence", "machine learning", "startup", "economy", "crypto", "global politics"):
        articles.extend(_fetch("everything", {"q": keyword, "pageSize": 20, "sortBy": "publishedAt"}))
    return articles

def _legacy_query(query):
    return _fetch("everything", {"q": query, "pageSize": 10, "sortBy": "publishedAt"})

# Ordered, explicitly enabled providers; first source yielding usable data wins.
# Preserve the legacy default for existing callers/tests. Hosted Phase 2 should
# set NEWS_PROVIDERS=fed_rss until public API content rights are confirmed.
def _provider_fetch(query=None):
    from . import news_providers
    providers = {
        "newsapi": lambda: _legacy_query(query) if query is not None else _legacy_news(),
        "newsdata": lambda: news_providers.newsdata(query),
        "fed_rss": lambda: news_providers.fed_rss(query),
    }
    order = list(dict.fromkeys(p.strip().lower() for p in os.getenv("NEWS_PROVIDERS", "newsapi").split(",") if p.strip()))
    if not order or any(p not in providers for p in order):
        logger.error("Invalid NEWS_PROVIDERS configuration")
        return []
    for provider in order:
        articles = providers[provider]()
        if articles:
            logger.info("News provider %s yielded %d articles", provider, len(articles))
            return articles
        logger.warning("News provider %s yielded no articles", provider)
    return []

def fetch_news():
    return _provider_fetch()

def fetch_news_query(query):
    return _provider_fetch(query)
