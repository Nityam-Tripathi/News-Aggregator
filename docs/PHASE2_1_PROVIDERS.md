# Phase 2.1 provider pilot (isolated staging only)

The ordered NEWS_PROVIDERS list supports newsapi, newsdata, fed_rss.
The first provider that returns usable data wins; this is fallback, not
simultaneous aggregation. No change to database schema, frontend or embeddings.
Missing keys, exhausted local budgets, throttling and unavailable responses
fall through. /ingest returns 503 if no provider supplies articles.
Per-process budgets and cooldowns are not account-wide; redeployment resets them.

## Recommended first hosted test
Set NEWS_PROVIDERS=fed_rss. Keep INGEST_SCHEDULER_ENABLED=false,
INGEST_RUN_ON_STARTUP=false and SEARCH_FETCH_FRESH=false.
Rotate the exposed INGEST_ADMIN_KEY before manual testing.
The Federal Reserve official press release RSS feed is keyless:
https://www.federalreserve.gov/feeds/press_all.xml
https://www.federalreserve.gov/feeds/feeds.htm
https://www.federalreserve.gov/disclaimer.htm
Board-produced text is generally public domain unless otherwise stated.
Do not ingest third-party materials, images or copyrighted items. Review
the actual feed for such exceptions before public deployment. Only headlines,
descriptions, dates and original links are used, with source attribution.
Coverage is narrow (US monetary/regulatory news), not general global news.

## NewsData adapter (disabled until authorized)
https://newsdata.io/terms
https://newsdata.io/documentation/v1/latest-news-api
The standard license is limited to personal/internal use. Do not enable on
public staging without confirming rights for storage, embeddings, LLM
processing and display of content. Once authorized, set NEWS_PROVIDERS=newsdata,fed_rss
and NEWSDATA_USE_AUTHORIZED=true; set NEWSDATA_API_KEY privately in Render.
Legacy v1 API, at most ten results per call; no full-text or images ingested.
Provider caps are conservative rolling local limits; free-tier delays apply.
Do not reuse NewsAPI.org on hosted staging without an appropriate license.

## Validation
Run the mocked unit tests and existing CI before manual deployment.
Test /ready and /ingest (single request), check nonzero inserted rows and
valid vectors. Then test retrieval, SSE, citation quality and memory usage.
No production promotion, schema migration, paid plan or scheduler change.
