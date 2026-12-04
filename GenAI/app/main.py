from fastapi import FastAPI
from .database import engine, SessionLocal
from .models import Base, NewsArticle
from .news_fetcher import fetch_news, fetch_news_query
from .embeddings import generate_embedding
from .rag_pipeline import generate_answer
from .scheduler import start_scheduler 

from datetime import datetime, timedelta
from collections import Counter
import re
import os

from fastapi.middleware.cors import CORSMiddleware

from .topics import TOPIC_PATTERN, article_keywords
from sqlalchemy import text, func

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

try:
    with engine.connect() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector;"))
        conn.commit()
except Exception as e:
    print(f"Warning: Could not create vector extension automatically: {e}")

Base.metadata.create_all(bind=engine)

@app.on_event("startup")
def start():
    start_scheduler()

@app.get("/")
def root():
    return {"message": "AI News Aggregator running"}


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


def technology_filter():
    article_text = func.concat_ws(" ", NewsArticle.title, NewsArticle.content)
    return article_text.op("~*")(r"\m(" + TOPIC_PATTERN + r")\M")


@app.post("/ingest")
def ingest():
    db = SessionLocal()
    try:
        articles = fetch_news()
        fetched_count = len(articles)
        inserted_count = 0
        skipped_count = 0
        failed_count = 0

        for article in articles:
            title = article.get("title")
            content = article.get("description") or ""
            published = article.get("publishedAt")

            try:
                published_time = datetime.fromisoformat(
                    published.replace("Z", "+00:00")
                ) if published else None
            except:
                published_time = None

            if title and content:
                exists = db.query(NewsArticle).filter(
                    NewsArticle.title == title
                ).first()

                if exists:
                    skipped_count += 1
                    continue

                combined_text = f"{title}. {content}"

                # 🔥 SAFE EMBEDDING
                try:
                    embedding = generate_embedding(combined_text)
                except:
                    failed_count += 1
                    embedding = [0.0] * 384

                news = NewsArticle(
                    title=title,
                    content=content,
                    url=article.get("url"),
                    image_url=article.get("urlToImage"),
                    published_at=published_time,
                    embedding=embedding
                )

                db.add(news)
                inserted_count += 1
            else:
                skipped_count += 1

        db.commit()
        print(
            "Manual ingestion complete: "
            f"fetched={fetched_count}, inserted={inserted_count}, "
            f"skipped={skipped_count}, embedding_failures={failed_count}"
        )
        return {
            "message": "News ingestion complete",
            "fetched": fetched_count,
            "inserted": inserted_count,
            "skipped": skipped_count,
            "embedding_failures": failed_count
        }

    finally:
        db.close()


@app.get("/ask")
def ask(query: str):
    db = SessionLocal()

    try:
        fresh_articles = fetch_news_query(query)

        for article in fresh_articles:
            title = article.get("title")
            content = article.get("description") or ""

            if not title or not content:
                continue

            exists = db.query(NewsArticle).filter(
                NewsArticle.title == title
            ).first()

            if exists:
                continue

            combined = f"{title}. {content}"

            try:
                embedding = generate_embedding(combined)
            except:
                embedding = [0.0] * 384

            published = article.get("publishedAt")

            try:
                published_time = datetime.fromisoformat(
                    published.replace("Z", "+00:00")
                ) if published else None
            except:
                published_time = None

            news = NewsArticle(
                title=title,
                content=content,
                url=article.get("url"),
                image_url=article.get("urlToImage"),
                published_at=published_time,
                embedding=embedding
            )

            db.add(news)

        db.commit()

        # 🔍 Semantic Search using pgvector cosine distance
        query_embedding = generate_embedding(query)

        results = db.query(NewsArticle).filter(technology_filter()).order_by(
            NewsArticle.embedding.cosine_distance(query_embedding)
        ).limit(5).all()

        context = "\n\n".join([
            f"{a.title}. {a.content}" for a in results
        ])

        try:
            answer = generate_answer(query, context)
        except:
            answer = context[:500]

        return {
            "query": query,
            "answer": answer,
            "sources": [
                {
                    "title": a.title,
                    "url": a.url,
                    "image": a.image_url,
                    "published_at": a.published_at
                }
                for a in results
            ]
        }

    finally:
        db.close()


@app.get("/top-news")
def top_news():
    db = SessionLocal()
    try:
        articles = db.query(NewsArticle).filter(technology_filter()).order_by(
            NewsArticle.published_at.desc().nullslast(), NewsArticle.id.desc()
        ).limit(10).all()

        return [
            {
                "title": a.title,
                "url": a.url,
                "image": a.image_url,
                "content": a.content,
                "published_at": a.published_at
            }
            for a in articles
        ]
    finally:
        db.close()


@app.get("/analytics")
def analytics():
    db = SessionLocal()
    try:
        articles = db.query(NewsArticle.title, NewsArticle.content).filter(technology_filter()).all()

        return [
            {"title": a.title, "content": a.content}
            for a in articles
        ]
    finally:
        db.close()


@app.get("/analytics/summary")
def analytics_summary():
    with SessionLocal() as db:
        rows = db.query(NewsArticle.title, NewsArticle.content).filter(technology_filter())
        counts = Counter()
        total = 0
        for title, content in rows.yield_per(500):
            total += 1
            counts.update(article_keywords(title, content))
        return {
            "total": total,
            "keywords": [{"word": word, "count": count} for word, count in counts.most_common(6)],
        }


@app.get("/trending")
def trending():
    db = SessionLocal()

    try:
        time_limit = datetime.utcnow() - timedelta(hours=24)

        articles = db.query(NewsArticle).filter(
            technology_filter(),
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
