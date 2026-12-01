import unittest
from unittest.mock import patch, Mock
from app import news_fetcher as nf, news_providers as np

class ProviderTests(unittest.TestCase):
    def setUp(self):
        for p in np._attempts:
            np._attempts[p].clear()
            np._blocked[p] = 0
        self.addCleanup(self.reset_state)

    def reset_state(self):
        for p in np._attempts:
            np._attempts[p].clear()
            np._blocked[p] = 0

    @patch.dict("os.environ", {"NEWS_PROVIDERS": "newsdata,fed_rss"})
    @patch.object(np, "fed_rss", return_value=[{"title": "fallback"}])
    @patch.object(np, "newsdata", return_value=[])
    def test_fallback(self, primary, fallback):
        self.assertEqual(nf.fetch_news(), [{"title": "fallback"}])
        primary.assert_called_once_with(None)
        fallback.assert_called_once_with(None)

    @patch.dict("os.environ", {"NEWS_PROVIDERS": "newsdata,fed_rss"})
    @patch.object(np, "fed_rss")
    @patch.object(np, "newsdata", return_value=[{"title": "primary"}])
    def test_primary_success(self, primary, fallback):
        self.assertEqual(nf.fetch_news_query("AI"), [{"title": "primary"}])
        primary.assert_called_once_with("AI")
        fallback.assert_not_called()

    @patch.dict("os.environ", {"NEWSDATA_USE_AUTHORIZED": "false", "NEWSDATA_API_KEY": "test"})
    @patch.object(np.requests, "get")
    def test_disabled_without_permission(self, get):
        self.assertEqual(np.newsdata(), [])
        get.assert_not_called()

    @patch.dict("os.environ", {"NEWSDATA_USE_AUTHORIZED": "true", "NEWSDATA_API_KEY": "test"})
    @patch.object(np.requests, "get")
    def test_newsdata_mapping(self, get):
        get.return_value = Mock(status_code=200)
        get.return_value.json.return_value = {"status": "success", "results": [
            {"title": "Tech", "description": "<b>Update</b>", "link": "https://example.org/news",
             "pubDate": "2026-11-26 08:00:00", "pubDateTZ": "UTC"},
            {"title": "bad", "description": None}]}
        result = np.newsdata("AI")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["description"], "Update")
        self.assertEqual(result[0]["publishedAt"], "2026-11-26T08:00:00+00:00")
        self.assertIsNone(result[0]["urlToImage"])

    @patch.dict("os.environ", {"NEWSDATA_USE_AUTHORIZED": "true", "NEWSDATA_API_KEY": "test"})
    @patch.object(np.requests, "get", return_value=Mock(status_code=429))
    def test_independent_backoff(self, get):
        self.assertEqual(np.newsdata(), [])
        self.assertEqual(np.newsdata(), [])
        get.assert_called_once()
        self.assertTrue(np._reserve("fed_rss"))

    @patch.object(np.requests, "get")
    def test_feed(self, get):
        response = get.return_value.__enter__.return_value
        response.status_code = 200
        response.iter_content.return_value = [b"<rss><channel><item><title>Rates</title><description>Policy update</description><link>https://www.federalreserve.gov/newsevents/pressreleases/test.htm</link><pubDate>Thu, 26 Nov 2026 10:00:00 GMT</pubDate></item></channel></rss>"]
        result = np.fed_rss("policy")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["title"], "Federal Reserve: Rates")

    @patch.object(np.requests, "get")
    def test_feed_rejects_dtd(self, get):
        response = get.return_value.__enter__.return_value
        response.status_code = 200
        response.iter_content.return_value = [b'<!DOCTYPE rss [<!ENTITY x "test">]><rss/>']
        self.assertEqual(np.fed_rss(), [])

    @patch.dict("os.environ", {"NEWS_PROVIDERS": "unknown,fed_rss"})
    @patch.object(np, "fed_rss")
    def test_invalid_provider_config(self, fallback):
        self.assertEqual(nf.fetch_news(), [])
        fallback.assert_not_called()
