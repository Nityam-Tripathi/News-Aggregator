import unittest
from unittest.mock import Mock, patch
from app import content_enrichment as ce

URL = "https://www.federalreserve.gov/newsevents/pressreleases/other20261120a.htm"
TITLE = "Federal Reserve: Bank survey"
BODY = ("The Board conducted a survey of financial officers about reserve management. "
        "Respondents described the operating framework and their expectations regarding liquidity. "
        "The survey compared responses across participating banks and identified the factors that "
        "influence their management of reserve balances over the reporting period.")
HTML = '<nav><p>Navigation</p></nav><div id="article"><p>For immediate release</p><p>'+BODY+'</p><script>ignore</script><p>Media contact: staff@example.org</p></div><footer><p>Footer</p></footer>'

class EnrichmentTests(unittest.TestCase):
    def setUp(self):
        ce._attempts.clear()
        ce._blocked_until = 0
        self.addCleanup(ce._attempts.clear)
        self.addCleanup(setattr, ce, "_blocked_until", 0)

    def test_extract_only_article(self):
        self.assertEqual(ce.extract_release(HTML, TITLE), BODY)

    def test_missing_or_restricted_article(self):
        self.assertIsNone(ce.extract_release("<p>"+BODY+"</p>", TITLE))
        self.assertIsNone(ce.extract_release(HTML.replace("</div>", "<p>Copyright 2026</p></div>"), TITLE))
        self.assertIsNone(ce.extract_release('<div id="article"><p>Bank survey</p></div>', TITLE))

    def test_strict_allowlist(self):
        self.assertTrue(ce.permitted_url(URL))
        for url in [URL.replace("https:", "http:"), URL+"?q=x", URL.replace(".gov/", ".gov.evil.example/"),
                    URL.replace(".gov/", ".gov:443/"), URL.replace("www.", "x@www."),
                    "https://www.federalreserve.gov/feeds/press_all.xml"]:
            self.assertFalse(ce.permitted_url(url), url)

    @patch.object(ce.requests, "get")
    def test_disallowed_url_not_fetched(self, get):
        self.assertEqual(ce.fetch_release("https://localhost/", TITLE)[1], "disallowed_url")
        get.assert_not_called()

    @patch.object(ce.requests, "get")
    def test_fetch_html(self, get):
        response = get.return_value.__enter__.return_value
        response.status_code = 200
        response.headers = {"Content-Type":"text/html"}
        response.iter_content.return_value = [HTML.encode()]
        self.assertEqual(ce.fetch_release(URL, TITLE), (BODY, "ok"))
        self.assertFalse(get.call_args.kwargs["allow_redirects"])

    @patch.object(ce.requests, "get")
    def test_redirect_not_followed(self, get):
        get.return_value.__enter__.return_value.status_code = 302
        self.assertEqual(ce.fetch_release(URL, TITLE), (None,"http_302"))
        get.assert_called_once()

    @patch.object(ce.requests, "get")
    def test_response_size_bound(self, get):
        response = get.return_value.__enter__.return_value
        response.status_code = 200
        response.headers = {"Content-Type":"text/html"}
        response.iter_content.return_value = [b"x"*(ce.MAX_BYTES+1)]
        self.assertEqual(ce.fetch_release(URL, TITLE)[1], "response_limit")

    @patch.object(ce.requests, "get")
    def test_rate_limit_backoff(self, get):
        get.return_value.__enter__.return_value.status_code = 429
        self.assertEqual(ce.fetch_release(URL,TITLE)[1],"http_429")
        self.assertEqual(ce.fetch_release(URL,TITLE)[1],"budget_or_backoff")
        get.assert_called_once()

    def db_fixture(self):
        db = Mock()
        db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = [(5,TITLE,"Bank survey",URL)]
        db.query.return_value.filter.return_value.update.return_value = 1
        return db

    @patch.object(ce, "fetch_release", return_value=(BODY,"ok"))
    @patch.object(ce, "generate_embeddings", return_value=[[0.1]*384])
    def test_update_existing_row_and_embedding(self, embed, fetch):
        db = self.db_fixture()
        stats = ce.enrich_stored_articles(db)
        self.assertEqual(stats["updated"],1)
        self.assertEqual(stats["next_after_id"],5)
        changes = db.query.return_value.filter.return_value.update.call_args.args[0]
        self.assertEqual(changes[ce.NewsArticle.content],BODY)
        self.assertEqual(len(changes[ce.NewsArticle.embedding]),384)
        db.commit.assert_called_once()
        db.execute.assert_not_called()

    @patch.object(ce, "fetch_release", return_value=(BODY,"ok"))
    @patch.object(ce, "generate_embeddings", side_effect=RuntimeError("failed"))
    def test_embedding_failure_does_not_overwrite(self, embed, fetch):
        db = self.db_fixture()
        self.assertEqual(ce.enrich_stored_articles(db)["updated"],0)
        db.query.return_value.filter.return_value.update.assert_not_called()
        db.commit.assert_not_called()

    @patch.object(ce, "fetch_release", return_value=(None,"insufficient_or_restricted_content"))
    def test_fetch_failure_preserves_row(self, fetch):
        db = self.db_fixture()
        self.assertEqual(ce.enrich_stored_articles(db)["updated"],0)
        db.query.return_value.filter.return_value.update.assert_not_called()
        db.commit.assert_not_called()
