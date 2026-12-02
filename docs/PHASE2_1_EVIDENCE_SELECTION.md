# General evidence selection pilot

Live 20-question benchmark: 10/12 supported (9 screened, 1 extractive),
8/8 unsupported abstentions. Q02 and Q04 rejected by word-order screening;
Q04 correction also failed. Rejected drafts were not recorded, so a false
positive is not established.

Opt-in ANSWER_EVIDENCE_SELECTION_ENABLED=true with ANSWER_CORRECTION_ENABLED=true.
When a completed answer has only weak_evidence_order issues and the existing
narrow extractive fallback has no match, build a bounded set of complete
paragraphs. Require query anchors and explicit numbers in one source, sentence
overlap, requested years in the paragraph, original screening and no obvious
unsafe markup. The model selects an ID or zero using the existing one correction
call. Validate the ID, exact normalized original paragraph and original screening
again. Never accept model-written text from this selection call. Return labeled
excerpt (quality extractive, retried true), not a verified generated answer.
No excerpts cached. Invalid selection, model failure or ambiguity can still
produce the safe verification fallback; no third call. If no candidates, use
existing corrective generation. No threshold changes or topic-specific answer
values. Normalization is deliberately limited; lexical anchors and model
relevance judgments do not prove entailment, completeness or question relevance.
Paragraphs may omit qualifications elsewhere in the article. Initial SSE drafts
remain provisional. No new provider or database changes.

Tests include authored mortgage/CPI-W candidates, an astronomy example, wrong
entity/year, citation/number/negation flags, invalid model output, exact source
identity and JSON/SSE paths. Actual rejected drafts not available; these are
regression examples not reproductions. Re-run all existing checks before staging;
then rerun the 20-question evaluation with fresh questions as a later holdout.
