# Phase 2.1 grounded correction and observability

The live December 2 benchmark retrieved the correct Regulation Z/M source but
returned a verification fallback twice; the rejected draft was not available,
so an unjustified rejection was not proven. The survey answer passed and the
unsupported stock question abstained. Preserve all existing screening checks.

This change increments the prompt/cache version and adds opt-in
ANSWER_CORRECTION_ENABLED=true (default false). Only a completed flagged answer
can trigger one corrective model call, using original evidence and bounded
screening issue codes, not the rejected draft. A 12-second SDK timeout and zero
SDK retries apply to correction. Corrections are screened by the same policy.
No retry on abstention or provider failure. Only screened answers are cached.
A correction may fail or abstain and can increase latency and model quota use.

JSON adds cache and retried fields; SSE done includes quality/cache/retried even
on hits. INFO logs use the Uvicorn logger and contain issue codes/status and
elapsed times, not raw answers or evidence. Existing Uvicorn access logging
may still contain query strings. JSON timing includes retrieval; SSE server
elapsed starts after retrieval. Client timing includes network and retrieval.

Initial SSE deltas still display an unverified draft. On rejection replace it
immediately with fallback; buffer any correction until screened. This is not a
guarantee of semantic entailment or complete safety. No retrieval cache added:
retrieval runs before answer cache so evidence changes invalidate cached answers.

CI: existing backend/frontend and migration checks, plus tests for successful
correction/cache, repeated rejection, provider errors, abstention, SSE replacement,
and prompt structure. Run a staged repeat benchmark after successful CI. Compare
supported-answer success, abstentions, incorrect acceptance and explicit cache
metadata. A larger 20-question human-reviewed evaluation is separate work.
Do not promote production, change schema or enable scheduled ingestion.
