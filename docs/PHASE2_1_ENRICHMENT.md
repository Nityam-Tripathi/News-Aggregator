# Phase 2.1 official article enrichment pilot

Official Federal Reserve Board text is generally public domain unless otherwise
indicated: https://www.federalreserve.gov/disclaimer.htm . Cite the Board and
retain source links. No third-party pages, PDFs, images, logos or linked reports
are downloaded. Review material for exceptions; keyword detection is not a
complete copyright check.

The admin-only POST /enrich endpoint is disabled by default. On the isolated
Phase 2 service only, enable FED_CONTENT_ENRICH_ENABLED=true after CI and source
review. Use the rotated INGEST_ADMIN_KEY as X-Admin-Key. Do not expose it.
Run /ready first. Call POST /enrich?after_id=0&limit=3, inspect response, then
use next_after_id to advance. Each call processes at most three stored short
Federal Reserve press-release rows (<240 characters). Failed rows remain
unchanged and can be revisited separately. Stop on provider throttling.
Repeat after new RSS ingestion, only with explicit admin action.

Parser requires #article and collects text paragraphs, not site chrome; it
rejects copyright markers in article region and inadequate content. No redirects,
arbitrary URL parameters or linked reports. 512 KiB response cap, 6,000 character
content cap, connection/read timeouts, conservative 30 page process-local daily
budget, cooldown on 403/429/503 and one enrichment job at a time. Time limit is
best effort (checked while receiving chunks). Process-local quotas reset on restart.
Only compare-and-set updates to content and matching embedding; no row deletion,
new row or schema migration. Existing URL identity and publication date preserved;
Postgres maintains generated full-text document and vector index. Cache identity
includes evidence, so updated content changes the cache key.

This is a manual bounded pilot, not a general-purpose scraper or automatic
enrichment job. Short official notices may only link to detailed minutes/survey
reports; the endpoint does not follow them. Whole-article embeddings may truncate
long text at the encoder token limit. Chunk retrieval and linked-report coverage
are separate work. Real HTML and live extraction must be verified on staging;
mocked tests alone do not prove coverage. Keep scheduler and query-time fetch off.
