import json
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from app import main
from app.answer_cache import AnswerCache
from app.answer_quality import QualityResult
from app.evidence_selection import passage_candidates, selected_excerpt, Passage, LABEL, sentence_units

ISSUES=("claim_1:weak_evidence_order",)
MORTGAGE="The agencies announced that the 2027 threshold for higher-priced mortgage loans that are subject to special appraisal requirements will increase from $34,200 to $35,500."
CREDIT="Specifically, based on the 3.9 percent annual percentage increase in the CPI-W as of June 1, 2026, Regulation Z and Regulation M generally will apply to consumer credit transactions and consumer leases of $76,300 or less in 2027. However, private education loans and loans secured by real property, such as mortgages, are subject to Regulation Z regardless of the amount of the loan."
ROWS=[{"source_id":1,"title":"Agencies announce dollar thresholds for smaller loan exemption from appraisal requirements for higher-priced mortgage loans","content":MORTGAGE},
      {"source_id":2,"title":"Agencies announce dollar thresholds for consumer credit and lease transactions","content":"By law, the agencies are required to adjust the thresholds annually.\n\n"+CREDIT}]
CONTEXT=json.dumps(ROWS)
Q2="What were the previous and new higher-priced mortgage loan appraisal exemption thresholds?"
Q4="What CPI-W percentage increase was used to adjust the 2027 consumer credit thresholds?"

class EvidenceSelectionTests(unittest.TestCase):
    def candidates(self,query):
        return passage_candidates(query,CONTEXT,2,ISSUES)

    def test_mortgage(self):
        candidates=self.candidates(Q2)
        self.assertTrue(candidates)
        self.assertIn(MORTGAGE,selected_excerpt('{"passage_id":1}',candidates,CONTEXT,2))

    def test_percentage_and_qualifications(self):
        candidates=self.candidates(Q4)
        self.assertTrue(candidates)
        self.assertIn(CREDIT,selected_excerpt('{"passage_id":1}',candidates,CONTEXT,2))

    def test_generic_non_financial(self):
        context=json.dumps([{"source_id":1,"title":"Astronomy survey","content":"The telescope detected 14 distant galaxies during the astronomy survey. The findings are preliminary."}])
        candidates=passage_candidates("How many distant galaxies were detected during the telescope astronomy survey?",context,1,ISSUES)
        self.assertTrue(candidates)
        self.assertIn("preliminary",selected_excerpt('{"passage_id":1}',candidates,context,1))

    def test_wrong_entity_and_year(self):
        for query in (Q4.replace("2027","2029"),Q2+" in India?",Q4.replace("consumer credit","Apple credit")):
            self.assertEqual(self.candidates(query),[])

    def test_not_an_override(self):
        for issue in ("unsupported_number","possible_negation","missing_citation","weak_evidence_overlap"):
            self.assertEqual(passage_candidates(Q2,CONTEXT,2,ISSUES+("claim_1:"+issue,)),[])

    def test_model_cannot_inject_text(self):
        candidates=self.candidates(Q2)
        for raw in ('{"passage_id":0}','{"passage_id":99}','{"passage_id":true}',
                    '{"passage_id":1,"answer":"invented"}','not json'):
            self.assertIsNone(selected_excerpt(raw,candidates,CONTEXT,2))

    def test_exact_source_identity(self):
        self.assertIsNone(selected_excerpt('{"passage_id":1}',[Passage(1,1,MORTGAGE.replace("35,500","99,000"))],CONTEXT,2))
        self.assertIsNone(selected_excerpt('{"passage_id":1}',[Passage(1,2,MORTGAGE)],CONTEXT,2))

    def test_sentence_split_keeps_decimal(self):
        self.assertEqual(len(sentence_units("Inflation rose 3.9 percent. Growth slowed.")),2)

    def test_prompt_only_passage_ids(self):
        from app.rag_pipeline import evidence_selection_options
        options=evidence_selection_options(Q2,self.candidates(Q2))
        data=json.loads(options["messages"][1]["content"])
        self.assertEqual(data["question"],Q2)
        self.assertTrue(data["candidates"])
        self.assertEqual(options["temperature"],0.0)

class EvidenceEndpointTests(unittest.TestCase):
    def setUp(self):
        main._rate_buckets.clear()
        main._global_requests.clear()
        self.addCleanup(main._rate_buckets.clear)
        self.addCleanup(main._global_requests.clear)
        self.client=TestClient(main.app)
        self.cache=AnswerCache()
        for p in (patch.object(main,"answer_cache",self.cache),
                  patch.object(main,"prepare_answer",return_value=(Q2,CONTEXT,[{"source_id":1},{"source_id":2}])),
                  patch.dict("os.environ",{"ANSWER_EXTRACTIVE_ENABLED":"false","ANSWER_CORRECTION_ENABLED":"true","ANSWER_EVIDENCE_SELECTION_ENABLED":"true"})):
            p.start()
            self.addCleanup(p.stop)

    @patch.object(main,"correct_answer")
    @patch.object(main,"select_evidence",return_value='{"passage_id":1}')
    @patch.object(main,"assess_answer",return_value=QualityResult(False,"flagged",1,1,ISSUES))
    @patch.object(main,"generate_answer",return_value="Rejected")
    def test_json_single_selection(self,generate,assess,select,correct):
        result=self.client.get("/ask",params={"query":Q2}).json()
        self.assertEqual((result["quality"],result["retried"]),("extractive",True))
        self.assertTrue(result["answer"].startswith(LABEL))
        self.assertFalse(self.cache.entries)
        select.assert_called_once()
        correct.assert_not_called()

    @patch.object(main,"correct_answer")
    @patch.object(main,"select_evidence",return_value='{"passage_id":0}')
    @patch.object(main,"assess_answer",return_value=QualityResult(False,"flagged",1,1,ISSUES))
    @patch.object(main,"generate_answer",return_value="Rejected")
    def test_abstain_selection_no_third_call(self,generate,assess,select,correct):
        result=self.client.get("/ask",params={"query":Q2}).json()
        self.assertEqual(result["quality"],"flagged")
        self.assertFalse(self.cache.entries)
        select.assert_called_once()
        correct.assert_not_called()

    @patch.object(main,"correct_answer_async")
    @patch.object(main,"select_evidence_async",return_value='{"passage_id":1}')
    @patch.object(main,"assess_answer",return_value=QualityResult(False,"flagged",1,1,ISSUES))
    def test_sse_single_selection(self,assess,select,correct):
        async def chunks(*args):
            yield "Rejected"
        with patch.object(main,"stream_answer",side_effect=chunks):
            response=self.client.get("/ask/stream",params={"query":Q2})
        self.assertIn('"quality": "extractive"',response.text)
        self.assertIn("35,500",response.text)
        self.assertFalse(self.cache.entries)
        select.assert_awaited_once()
        correct.assert_not_called()
