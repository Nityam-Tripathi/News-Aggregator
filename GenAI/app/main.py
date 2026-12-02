from fastapi import FastAPI, HTTPException, Query, Header, Request, Depends
from secrets import compare_digest
import logging
from .database import engine, SessionLocal
from .deployment import verify_deployment, EXPECTED_REVISION
from .ingestion import ingest_articles
from .answer_cache import answer_cache, cache_key
from .extractive_fallback import extractive_excerpt
from .evidence_selection import passage_candidates, selected_excerpt
from .answer_quality import assess_answer, evidence_context, FALLBACK
from fastapi.responses import StreamingResponse
import json
from contextlib import aclosing
from .models import Base, NewsArticle
from .news_fetcher import fetch_news, fetch_news_query
from .embeddings import generate_embedding
from .rag_pipeline import generate_answer, stream_answer, model_name, PROMPT_VERSION, correct_answer, correct_answer_async, select_evidence, select_evidence_async
from .hybrid import search_articles
from .scheduler import start_scheduler, stop_scheduler 

from datetime import datetime, timedelta, timezone
from collections import Counter, deque
from threading import Lock
from time import monotonic
import re
import os

from fastapi.middleware.cors import CORSMiddleware

from sqlalchemy import text, func

app = FastAPI()
logger = logging.getLogger(__name__)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in os.getenv("CORS_ORIGINS", "https://insightstream-three.vercel.app,http://localhost:5173,http://localhost:8080").split(",") if origin.strip()],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Schema changes are managed explicitly by Alembic.

@app.on_event("startup")
def start():
    # Do not serve traffic or start ingestion against an unverified database.
    try:
        verify_deployment()
    except Exception:
        raise RuntimeError('Phase 2 database identity or schema verification failed') from None
    start_scheduler()

@app.on_event("shutdown")
def shutdown():
    stop_scheduler()

@app.get("/")
def root():
    return {"message": "AI News Aggregator running"}


@app.get("/ready")
def ready():
    try:
        verify_deployment()
    except Exception:
        raise HTTPException(status_code=503, detail="Database identity or schema not ready") from None
    return {"status": "ok", "database": "reachable", "schema_revision": EXPECTED_REVISION}


@app.get("/test")
def test():
    return {"status": "ok"}


# 🔥 SAFE DB HANDLER
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@app.post("/ingest")
def ingest(x_admin_key: str = Header(default="")):
    admin_key = os.getenv('INGEST_ADMIN_KEY')
    if not admin_key:
        raise HTTPException(status_code=503, detail='Manual ingestion is disabled')
    if not compare_digest(x_admin_key.encode('utf-8'), admin_key.encode('utf-8')):
        raise HTTPException(status_code=403, detail='Forbidden')
    articles = fetch_news()
    if not articles:
        raise HTTPException(status_code=503, detail="No news available from configured providers")
    db = SessionLocal()
    try:
        return {"message": "News ingestion complete", **ingest_articles(db, articles)}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@app.post("/enrich")
def enrich(x_admin_key: str = Header(default=""), after_id: int = Query(0, ge=0),
           limit: int = Query(3, ge=1, le=3)):
    admin_key = os.getenv("INGEST_ADMIN_KEY")
    if not admin_key:
        raise HTTPException(status_code=503, detail="Manual enrichment is disabled")
    if not compare_digest(x_admin_key.encode("utf-8"), admin_key.encode("utf-8")):
        raise HTTPException(status_code=403, detail="Forbidden")
    if os.getenv("FED_CONTENT_ENRICH_ENABLED", "false").lower() != "true":
        raise HTTPException(status_code=503, detail="Official content enrichment is disabled")
    from .content_enrichment import enrich_stored_articles
    db = SessionLocal()
    try:
        result = enrich_stored_articles(db, after_id, limit)
        if result["status"] == "busy":
            raise HTTPException(status_code=409, detail="An enrichment job is already running")
        return result
    finally:
        db.close()


# Per-process limits; use a shared store for multi-worker deployments.
_rate_lock = Lock()
_rate_buckets = {}
_global_requests = deque()

def limit_search(request: Request):
    now = monotonic()
    key = request.client.host if request.client else "unknown"
    with _rate_lock:
        for ip, bucket in list(_rate_buckets.items()):
            if not bucket or bucket[-1] <= now - 60:
                del _rate_buckets[ip]
        while _global_requests and _global_requests[0] <= now - 60:
            _global_requests.popleft()
        bucket = _rate_buckets.get(key, deque())
        while bucket and bucket[0] <= now - 60:
            bucket.popleft()
        if len(bucket) >= 5 or len(_global_requests) >= 30:
            raise HTTPException(status_code=429, detail="Too many search requests. Try again shortly.",
                                headers={"Retry-After": "60"})
        bucket.append(now)
        _rate_buckets[key] = bucket
        _global_requests.append(now)

NO_RESULTS = "No sufficiently relevant news articles found."

def prepare_answer(query):
    query = query.strip()
    if not query:
        raise HTTPException(status_code=422, detail="Query must not be blank")
    db = SessionLocal()
    try:
        if os.getenv("SEARCH_FETCH_FRESH", "false").lower() == "true":
            ingest_articles(db, fetch_news_query(query))
        try:
            embedding = generate_embedding(query)
        except Exception:
            logger.warning("Query embedding failed")
            raise HTTPException(status_code=503, detail="Search temporarily unavailable")
        results = search_articles(db, query, embedding)
        context = evidence_context(results)
        sources = [{"source_id":i,"title":a.title,"url":a.url,"image":a.image_url,
            "published_at":a.published_at.isoformat() if a.published_at else None} for i,a in enumerate(results,1)]
        return query, context, sources
    finally:
        db.close()


# Use the configured Uvicorn logger so INFO diagnostics appear in hosted logs.
# Only bounded status codes and timings; no raw answers, context or credentials.
answer_logger = logging.getLogger("uvicorn.error").getChild("insightstream.answer")

def correction_enabled():
    return os.getenv("ANSWER_CORRECTION_ENABLED", "false").strip().lower() == "true"

def try_excerpt(query, context, sources, quality):
    if os.getenv("ANSWER_EXTRACTIVE_ENABLED", "false").strip().lower() != "true":
        return None
    return extractive_excerpt(query, context, len(sources), quality.issues)

def correction_candidates(query, context, sources, quality):
    if os.getenv("ANSWER_EVIDENCE_SELECTION_ENABLED", "false").strip().lower() != "true":
        return []
    return passage_candidates(query, context, len(sources), quality.issues)

def log_answer(endpoint, cache_status, quality, retried, started):
    answer_logger.info("answer_result endpoint=%s cache=%s quality=%s retried=%s elapsed_ms=%.1f",
                       endpoint, cache_status, quality, retried, (monotonic()-started)*1000)

@app.get("/ask", dependencies=[Depends(limit_search)])
def ask(query: str = Query(..., min_length=1, max_length=500)):
    started = monotonic()
    query, context, sources = prepare_answer(query)
    if not sources:
        log_answer("json", "bypass", "no_results", False, started)
        return {"query":query,"answer":NO_RESULTS,"sources":[],"quality":"no_results","cache":"bypass","retried":False}
    key = cache_key(query, context, sources, model_name(), PROMPT_VERSION)
    answer = answer_cache.get(key)
    cache_status = "hit" if answer is not None else "miss"
    retried = False
    if answer is None:
        try:
            answer = generate_answer(query, context)
        except Exception:
            answer_logger.warning("answer_generation_failed endpoint=json")
            raise HTTPException(status_code=503, detail="Answer generation temporarily unavailable")
        quality = assess_answer(answer, context, len(sources))
        if not quality.accepted:
            answer_logger.info("answer_screening endpoint=json attempt=1 issues=%s", quality.issues)
            excerpt = try_excerpt(query, context, sources, quality)
            if excerpt is not None:
                log_answer("json", cache_status, "extractive", False, started)
                return {"query":query,"answer":excerpt,"sources":sources,"quality":"extractive",
                        "cache":cache_status,"retried":False}
            if correction_enabled():
                retried = True
                try:
                    candidates = correction_candidates(query, context, sources, quality)
                    if candidates:
                        selection = select_evidence(query, candidates)
                        excerpt = selected_excerpt(selection, candidates, context, len(sources))
                        if excerpt is not None:
                            log_answer("json", cache_status, "extractive", True, started)
                            return {"query":query,"answer":excerpt,"sources":sources,"quality":"extractive",
                                    "cache":cache_status,"retried":True}
                        answer_logger.info("answer_evidence_selection endpoint=json status=no_valid_selection")
                    else:
                        answer = correct_answer(query, context, quality.issues)
                        quality = assess_answer(answer, context, len(sources))
                        if not quality.accepted:
                            answer_logger.info("answer_screening endpoint=json attempt=2 issues=%s", quality.issues)
                except Exception:
                    answer_logger.warning("answer_correction_failed endpoint=json")
            if not quality.accepted:
                log_answer("json", cache_status, "flagged", retried, started)
                return {"query":query,"answer":FALLBACK,"sources":sources,"quality":"flagged","cache":cache_status,"retried":retried}
        if quality.status == "screened":
            answer_cache.put(key, answer)
    else:
        quality = assess_answer(answer, context, len(sources))
        # A cached answer still has to satisfy the current screening policy.
        if not quality.accepted:
            answer = FALLBACK
    log_answer("json", cache_status, quality.status, retried, started)
    return {"query":query,"answer":answer,"sources":sources,"quality":quality.status,
            "cache":cache_status,"retried":retried}

def sse(event, data):
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

async def answer_events(query, context, sources):
    started = monotonic()
    yield sse("sources", sources)
    if not sources:
        yield sse("delta", {"text":NO_RESULTS})
        log_answer("sse", "bypass", "no_results", False, started)
        yield sse("done", {"quality":"no_results","cache":"bypass","retried":False})
        return
    key = cache_key(query, context, sources, model_name(), PROMPT_VERSION)
    cached = answer_cache.get(key)
    if cached is not None:
        quality = assess_answer(cached, context, len(sources))
        yield sse("delta", {"text":cached if quality.accepted else FALLBACK})
        log_answer("sse", "hit", quality.status, False, started)
        yield sse("done", {"quality":quality.status,"cache":"hit","retried":False})
        return
    parts = []
    retried = False
    try:
        async with aclosing(stream_answer(query, context)) as stream:
            async for delta in stream:
                parts.append(delta)
                yield sse("delta", {"text":delta})
        answer = "".join(parts)
        if not answer.strip():
            raise ValueError("Empty answer stream")
        quality = assess_answer(answer, context, len(sources))
        if not quality.accepted:
            answer_logger.info("answer_screening endpoint=sse attempt=1 issues=%s", quality.issues)
            # Remove the unverified draft immediately. Never stream a retry draft.
            yield sse("replace", {"text":FALLBACK})
            excerpt = try_excerpt(query, context, sources, quality)
            if excerpt is not None:
                yield sse("replace", {"text":excerpt})
                log_answer("sse", "miss", "extractive", False, started)
                yield sse("done", {"quality":"extractive","cache":"miss","retried":False})
                return
            if correction_enabled():
                retried = True
                try:
                    candidates = correction_candidates(query, context, sources, quality)
                    if candidates:
                        selection = await select_evidence_async(query, candidates)
                        excerpt = selected_excerpt(selection, candidates, context, len(sources))
                        if excerpt is not None:
                            yield sse("replace", {"text":excerpt})
                            log_answer("sse", "miss", "extractive", True, started)
                            yield sse("done", {"quality":"extractive","cache":"miss","retried":True})
                            return
                        answer_logger.info("answer_evidence_selection endpoint=sse status=no_valid_selection")
                    else:
                        answer = await correct_answer_async(query, context, quality.issues)
                        quality = assess_answer(answer, context, len(sources))
                        if quality.accepted:
                            yield sse("replace", {"text":answer})
                        else:
                            answer_logger.info("answer_screening endpoint=sse attempt=2 issues=%s", quality.issues)
                except Exception:
                    answer_logger.warning("answer_correction_failed endpoint=sse")
        if quality.status == "screened":
            answer_cache.put(key, answer)
        log_answer("sse", "miss", quality.status, retried, started)
        yield sse("done", {"quality":quality.status,"cache":"miss","retried":retried})
    except Exception:
        answer_logger.warning("answer_streaming_failed")
        yield sse("error", {"message":"Answer generation interrupted. Please retry."})

@app.get("/ask/stream", dependencies=[Depends(limit_search)])
def ask_stream(query: str = Query(..., min_length=1, max_length=500)):
    query, context, sources = prepare_answer(query)
    return StreamingResponse(answer_events(query, context, sources), media_type="text/event-stream",
        headers={"Cache-Control":"no-cache, no-transform","X-Accel-Buffering":"no"})

@app.get("/freshness")
def freshness():
    db = SessionLocal()
    try:
        latest = db.query(func.max(NewsArticle.published_at)).scalar()
        if latest is None:
            return {"latest_published_at": None, "age_hours": None, "stale": True}
        if latest.tzinfo is None:
            latest = latest.replace(tzinfo=timezone.utc)
        age = max(0, (datetime.now(timezone.utc) - latest).total_seconds() / 3600)
        return {"latest_published_at": latest.isoformat(), "age_hours": round(age, 2), "stale": age >= 24}
    finally:
        db.close()


@app.get("/top-news")
def top_news():
    db = SessionLocal()
    try:
        articles = db.query(NewsArticle).order_by(
            NewsArticle.published_at.desc().nullslast(), NewsArticle.id.desc()
        ).limit(10).all()

        return [
            {
                "title": a.title,
                "url": a.url,
                "image": a.image_url,
                "content": a.content,
                "published_at": a.published_at.isoformat() if a.published_at else None
            }
            for a in articles
        ]
    finally:
        db.close()


@app.get("/analytics")
def analytics():
    db = SessionLocal()
    try:
        articles = db.query(NewsArticle).all()

        return [
            {"title": a.title, "content": a.content}
            for a in articles
        ]
    finally:
        db.close()


@app.get("/trending")
def trending():
    db = SessionLocal()

    try:
        time_limit = datetime.utcnow() - timedelta(hours=24)

        articles = db.query(NewsArticle).filter(
            NewsArticle.published_at != None,
            NewsArticle.published_at >= time_limit
        ).all()

        words = []

        for a in articles:
            clean = re.sub(r'[^a-zA-Z0-9 ]', '', a.title.lower())
            words.extend(clean.split())

        stopwords = {
            "the", "is", "in", "on", "at", "a", "an", "and",
            "to", "of", "for", "with", "by", "from", "as"
        }

        filtered = [w for w in words if w not in stopwords and len(w) > 3]

        counts = Counter(filtered).most_common(10)

        return [{"topic": w, "count": c} for w, c in counts]

    finally:
        db.close()


# 🚀 Render start
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 10000))
    )
