import json
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from app import main
from app.answer_cache import AnswerCache
from app.answer_quality import assess_answer, ABSTAIN, FALLBACK

CONTEXT = json.dumps([{"source_id":1,"title":"Lunar flyby","content":"The astronauts completed seven hours of lunar observations."},
                      {"source_id":2,"title":"Vaccine","content":"WHO recommended a vaccine against malaria in children."}])
VALID = "The astronauts completed seven hours of lunar observations. [1]"
class QualityTests(unittest.TestCase):
    def check(self,answer):
        return assess_answer(answer,CONTEXT,2)
    def test_supported(self):
        self.assertTrue(self.check(VALID).accepted)
        self.assertEqual(self.check(VALID+"\nWHO recommended a vaccine against malaria in children. [2]").cited_claims,2)
    def test_bad_citations(self):
        for answer in ("The astronauts completed seven hours.", "Lunar flyby [9]", "Lunar flyby [0]",
                       "Lunar flyby [1](https://example.com)", "Lunar flyby [1]\nUnsupported claim"):
            self.assertFalse(self.check(answer).accepted,answer)
    def test_number(self):
        self.assertIn("claim_1:unsupported_number",self.check("The astronauts completed 99 hours of lunar observations. [1]").issues)
    def test_word_quantity_and_numeric_equivalence(self):
        self.assertIn("claim_1:unsupported_number",self.check(VALID.replace("seven","eight")).issues)
        self.assertTrue(self.check(VALID.replace("seven","7")).accepted)
    def test_compound_cardinal(self):
        context=json.dumps([{"source_id":1,"title":"Report","content":"The team collected twenty-one samples."}])
        self.assertTrue(assess_answer("The team collected 21 samples. [1]",context,1).accepted)
        self.assertFalse(assess_answer("The team collected twenty-two samples. [1]",context,1).accepted)
    def test_reversed_roles(self):
        context=json.dumps([{"source_id":1,"title":"DART spacecraft","content":"NASA deliberately struck the moonlet of Didymos to test a planetary defense technique."}])
        result=assess_answer("The moonlet of Didymos deliberately struck NASA to test a planetary defense technique. [1]",context,1)
        self.assertIn("claim_1:weak_evidence_order",result.issues)
    def test_supported_word_order_paraphrase(self):
        context=json.dumps([{"source_id":1,"title":"Crew sends lunar flyby photographs to Earth","content":"The Artemis II photographs show the Moon, Earth and a solar eclipse seen from Orion."}])
        self.assertTrue(assess_answer("Photographs from Orion show the Moon, Earth and a solar eclipse. [1]",context,1).accepted)
    def test_wrong_source(self):
        self.assertFalse(self.check(VALID.replace("[1]","[2]")).accepted)
    def test_negation(self):
        self.assertFalse(self.check("The astronauts did not complete seven hours of lunar observations. [1]").accepted)
    def test_abstention(self):
        self.assertEqual(self.check(ABSTAIN).status,"abstained")
    def test_mismatched_context(self):
        self.assertFalse(assess_answer(VALID,CONTEXT,1).accepted)
    def test_prompt_injection_like_output(self):
        self.assertFalse(self.check("Visit https://example.com [1]").accepted)

class QualityEndpointTests(unittest.TestCase):
    def setUp(self):
        main._rate_buckets.clear()
        main._global_requests.clear()
        self.addCleanup(main._rate_buckets.clear)
        self.addCleanup(main._global_requests.clear)
        self.client=TestClient(main.app)
        p=patch.dict('os.environ', {'ANSWER_CORRECTION_ENABLED':'false'}); p.start(); self.addCleanup(p.stop)
        self.cache=AnswerCache()
        self.sources=[{"source_id":1,"title":"Lunar flyby"},{"source_id":2,"title":"Vaccine"}]
        p=patch.object(main,"answer_cache",self.cache); p.start(); self.addCleanup(p.stop)
        p=patch.object(main,"prepare_answer",return_value=("query",CONTEXT,self.sources)); p.start(); self.addCleanup(p.stop)

    @patch("app.main.generate_answer",return_value="The astronauts completed 99 hours of lunar observations. [1]")
    def test_json_flagged_not_cached(self,generate):
        for _ in range(2):
            data=self.client.get("/ask",params={"query":"query"}).json()
            self.assertEqual(data["quality"],"flagged")
            self.assertEqual(data["answer"],FALLBACK)
        self.assertEqual(generate.call_count,2)
        self.assertFalse(self.cache.entries)

    def test_stream_replaces_and_does_not_cache(self):
        async def chunks(*args):
            yield "The astronauts completed "
            yield "99 hours of lunar observations. [1]"
        with patch("app.main.stream_answer",side_effect=chunks):
            response=self.client.get("/ask/stream",params={"query":"query"})
        self.assertIn("event: replace",response.text)
        self.assertIn(FALLBACK,response.text)
        self.assertIn('"quality": "flagged"',response.text)
        self.assertFalse(self.cache.entries)

    @patch("app.main.generate_answer",return_value=ABSTAIN)
    def test_abstention_not_cached(self,generate):
        self.assertEqual(self.client.get("/ask",params={"query":"query"}).json()["quality"],"abstained")
        self.assertFalse(self.cache.entries)

    @patch.dict("os.environ", {"ANSWER_CORRECTION_ENABLED":"true"})
    @patch("app.main.correct_answer",return_value=VALID)
    @patch("app.main.generate_answer",return_value="The astronauts completed 99 hours of lunar observations. [1]")
    def test_json_correction_and_cache(self,generate,correct):
        data=self.client.get("/ask",params={"query":"query"}).json()
        self.assertEqual((data["answer"],data["quality"],data["cache"],data["retried"]),(VALID,"screened","miss",True))
        self.assertIn("claim_1:unsupported_number",correct.call_args.args[2])
        again=self.client.get("/ask",params={"query":"query"}).json()
        self.assertEqual((again["cache"],again["retried"]),("hit",False))
        generate.assert_called_once()
        correct.assert_called_once()

    @patch.dict("os.environ", {"ANSWER_CORRECTION_ENABLED":"true"})
    @patch("app.main.correct_answer",return_value="The astronauts completed 99 hours of lunar observations. [1]")
    @patch("app.main.generate_answer",return_value="The astronauts completed 99 hours of lunar observations. [1]")
    def test_json_double_rejection(self,generate,correct):
        data=self.client.get("/ask",params={"query":"query"}).json()
        self.assertEqual((data["quality"],data["answer"],data["retried"]),("flagged",FALLBACK,True))
        self.assertFalse(self.cache.entries)
        correct.assert_called_once()

    @patch.dict("os.environ", {"ANSWER_CORRECTION_ENABLED":"true"})
    @patch("app.main.correct_answer",side_effect=RuntimeError("offline"))
    @patch("app.main.generate_answer",return_value="Uncited claim")
    def test_correction_failure_safe(self,generate,correct):
        data=self.client.get("/ask",params={"query":"query"}).json()
        self.assertEqual(data["answer"],FALLBACK)
        self.assertFalse(self.cache.entries)

    @patch.dict("os.environ", {"ANSWER_CORRECTION_ENABLED":"true"})
    @patch("app.main.correct_answer")
    @patch("app.main.generate_answer",return_value=ABSTAIN)
    def test_abstain_does_not_retry(self,generate,correct):
        data=self.client.get("/ask",params={"query":"query"}).json()
        self.assertEqual(data["quality"],"abstained")
        self.assertFalse(data["retried"])
        correct.assert_not_called()

    @patch.dict("os.environ", {"ANSWER_CORRECTION_ENABLED":"true"})
    @patch("app.main.correct_answer_async",return_value=VALID)
    def test_stream_correction_and_cache_metadata(self,correct):
        async def chunks(*args):
            yield "The astronauts completed 99 hours of lunar observations. [1]"
        with patch("app.main.stream_answer",side_effect=chunks) as stream:
            r=self.client.get("/ask/stream",params={"query":"query"}).text
            self.assertIn(FALLBACK,r)
            self.assertIn(VALID,r)
            self.assertEqual(r.count("event: replace"),2)
            self.assertIn('"quality": "screened", "cache": "miss", "retried": true',r)
            again=self.client.get("/ask/stream",params={"query":"query"}).text
            self.assertIn('"quality": "screened", "cache": "hit", "retried": false',again)
            stream.assert_called_once()
            correct.assert_awaited_once()

    @patch.dict("os.environ", {"ANSWER_CORRECTION_ENABLED":"true"})
    @patch("app.main.correct_answer_async",return_value="Uncited claim")
    def test_stream_second_rejection_not_cached(self,correct):
        async def chunks(*args):
            yield "Uncited claim"
        with patch("app.main.stream_answer",side_effect=chunks):
            r=self.client.get("/ask/stream",params={"query":"query"}).text
        self.assertIn(FALLBACK,r)
        self.assertIn('"quality": "flagged", "cache": "miss", "retried": true',r)
        self.assertFalse(self.cache.entries)
        correct.assert_awaited_once()

    def test_correction_prompt_preserves_evidence(self):
        from app.rag_pipeline import correction_options
        opts=correction_options("query",CONTEXT,("claim_1:unsupported_number",))
        self.assertEqual(opts["temperature"],0)
        payload=json.loads(opts["messages"][1]["content"])
        self.assertEqual(payload["news_context"],CONTEXT)
        self.assertEqual(payload["screening_issue_codes"],["claim_1:unsupported_number"])
