import logging
import os

import requests
from dotenv import load_dotenv

from .topics import article_keywords

load_dotenv()

TECH_QUERY = 'AI OR "artificial intelligence" OR technology OR software OR semiconductor OR cybersecurity OR robotics'


def request_articles(endpoint, **params):
    try:
        response = requests.get(
            f"https://newsapi.org/v2/{endpoint}",
            params=params,
            headers={"X-Api-Key": os.getenv("NEWS_API_KEY", "")},
            timeout=8,
        )
        response.raise_for_status()
        articles = response.json().get("articles", [])
    except (requests.RequestException, ValueError) as exc:
        logging.warning("NewsAPI %s request failed (%s)", endpoint, type(exc).__name__)
        return []
    return [article for article in articles
            if article_keywords(article.get("title"), article.get("description"))]


def fetch_news():
    headlines = request_articles("top-headlines", country="us", category="technology", pageSize=20)
    stories = request_articles("everything", q=TECH_QUERY, language="en", sortBy="publishedAt", pageSize=20)
    return headlines + stories


def fetch_news_query(query):
    return request_articles("everything", q=f"({query}) AND ({TECH_QUERY})",
                            language="en", sortBy="publishedAt", pageSize=10)
