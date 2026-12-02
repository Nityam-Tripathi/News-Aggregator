# Extractive fallback pilot and live evaluation

Opt in with ANSWER_EXTRACTIVE_ENABLED=true after CI. Only on weak-evidence-order
rejections, for two narrowly defined dollar-threshold question profiles
(Regulation Z/M and higher-priced mortgage appraisal). A candidate must have
explicit subject and relation cues, matching query anchors and requested years,
one unambiguous complete paragraph, and pass unchanged deterministic evidence
screening. Return it with a clear excerpt label and source citation; quality is
extractive, not screened. Do not cache excerpts or retry the model if returned.
If no safe match, keep the existing corrective attempt and fallback.
The heuristic is intentionally incomplete and may abstain on valid paraphrases.
The source paragraph is evidence, not a guarantee that the question is answered.
No global threshold changes, no external calls for excerpt selection. Initial
streaming drafts remain provisional. No retrieval cache or provider change.

Twenty human-review cases are in tests/fixtures/phase2_live_eval.json, derived
from the five inspected enriched official releases and proposed out-of-corpus
questions. Expected unsupported labels must be confirmed against the full
current corpus; this is not an independent holdout. No live execution yet.
Run python tests/phase2_live_eval.py --batch 1 from GenAI after deployment.
Run batches 2–4 separately, at least 65 seconds after the previous batch's last
request, with no concurrent searches. Stop on 429/503. Each batch sends at most
five requests; at most one correction per flagged request. No NewsAPI calls if
SEARCH_FETCH_FRESH=false. Evaluate correctness, relevant source citation,
abstention, excerpt utility, cache/retry status and latency manually.
