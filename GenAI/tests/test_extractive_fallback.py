import json
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from app import main
from app.answer_cache import AnswerCache
from app.extractive_fallback import extractive_excerpt, LABEL

TITLE = "Federal Reserve: Agencies announce dollar thresholds for consumer credit and lease transactions under Regulation Z and Regulation M"
PARAGRAPH = "Regulation Z and Regulation M generally will apply to consumer credit transactions and consumer leases of $76,300 or less in 2027. However, private education loans and loans secured by real property are subject to Regulation Z regardless of the amount of the loan."
QUERY = "What dollar threshold applies to consumer credit transactions and leases in 2027 under Regulation Z and Regulation M?"
# Include inflected form in source title for conservative lexical matching.
CONTEXT = json.dumps([{"source_id":1,"title":TITLE+"; threshold applies to leases", "content":PARAGRAPH}])
ISSUES = ("claim_1:weak_evidence_order",)

class ExtractiveTests(unittest.TestCase):
    def test_preserves_full_qualifier(self):
        self.assertEqual(extractive_excerpt(QUERY,CONTEXT,1,ISSUES),LABEL+PARAGRAPH+" [1]")

    def test_no_unsupported_number_or_negation_override(self):
        for reason in ("unsupported_number","possible_negation","missing_citation","weak_evidence_overlap"):
            self.assertIsNone(extractive_excerpt(QUERY,CONTEXT,1,ISSUES+("claim_1:"+reason,)))

    def test_unrelated_entity_or_year(self):
        for query in (QUERY.replace("2027","2029"), QUERY.replace("consumer credit","Apple consumer credit"),
                      "What was Apple's stock price?", QUERY.replace("applies","does not apply")):
            self.assertIsNone(extractive_excerpt(query,CONTEXT,1,ISSUES))

    def test_ambiguous_candidates(self):
        context=json.dumps([{"source_id":1,"title":TITLE+"; threshold applies to leases","content":PARAGRAPH+"\n\n"+PARAGRAPH.replace("76,300","77,300")}])
        self.assertIsNone(extractive_excerpt(QUERY,context,1,ISSUES))

    def test_invalid_context(self):
        self.assertIsNone(extractive_excerpt(QUERY,CONTEXT,2,ISSUES))

class ExtractiveEndpointTests(unittest.TestCase):
    def setUp(self):
        main._rate_buckets.clear()
        main._global_requests.clear()
        self.addCleanup(main._rate_buckets.clear)
        self.addCleanup(main._global_requests.clear)
        self.client=TestClient(main.app)
        self.cache=AnswerCache()
        for p in (patch.object(main,"answer_cache",self.cache),
                  patch.object(main,"prepare_answer",return_value=(QUERY,CONTEXT,[{"source_id":1,"title":TITLE}])),
                  patch.dict("os.environ",{"ANSWER_EXTRACTIVE_ENABLED":"true","ANSWER_CORRECTION_ENABLED":"true"})):
            p.start()
            self.addCleanup(p.stop)

    @patch.object(main,"correct_answer")
    @patch.object(main,"assess_answer")
    @patch.object(main,"generate_answer",return_value="Rejected draft")
    def test_json_excerpt_not_cached(self,generate,assess,correct):
        from app.answer_quality import QualityResult
        assess.return_value=QualityResult(False,"flagged",1,1,ISSUES)
        data=self.client.get("/ask",params={"query":QUERY}).json()
        self.assertEqual(data["quality"],"extractive")
        self.assertTrue(data["answer"].startswith(LABEL))
        self.assertFalse(self.cache.entries)
        correct.assert_not_called()

    @patch.object(main,"correct_answer_async")
    @patch.object(main,"assess_answer")
    def test_stream_excerpt(self,assess,correct):
        from app.answer_quality import QualityResult
        assess.return_value=QualityResult(False,"flagged",1,1,ISSUES)
        async def chunks(*args):
            yield "Rejected draft"
        with patch.object(main,"stream_answer",side_effect=chunks):
            r=self.client.get("/ask/stream",params={"query":QUERY}).text
        self.assertIn('"quality": "extractive"',r)
        self.assertIn("76,300",r)
        self.assertFalse(self.cache.entries)
        correct.assert_not_called()
