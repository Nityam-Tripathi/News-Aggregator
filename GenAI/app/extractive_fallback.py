"""Conservative extractive fallback: return a labeled passage, not an inferred answer."""
import json
import re
from .answer_quality import assess_answer, terms

# Deliberately restricted to explicit dollar-threshold questions for this pilot.
# No broad semantic relevance claim, no fallback on unsupported numbers/negation.
QUESTION = re.compile(r"\b(?:what|which)\b.*\b(?:dollar|loan|appraisal|credit|lease)\b.*\bthreshold\b|\b(?:what|which)\b.*\bthreshold\b", re.I)
CURRENCY = re.compile(r"\$\s*\d[\d,]*(?:\.\d+)?")
YEARS = re.compile(r"\b(?:19|20)\d{2}\b")
QUESTION_STOP = set("what which dollar threshold amount applies apply applicable transactions transaction leases lease latest release announced announcement federal reserve board november january december october in under question generally please tell me change changes previous new".split())
LABEL = "Relevant source excerpt (rather than a verified generated answer):\n\n"

def extractive_excerpt(query, context, source_count, issues):
    if not issues or not all(re.fullmatch(r"claim_\d+:weak_evidence_order", i) for i in issues):
        return None
    if not QUESTION.search(query) or re.search(r"\b(?:not|never|except|unless|exclude|excluding|compare|difference|why|how|forecast|predict|will not)\b", query, re.I):
        return None
    q = query.casefold()
    # Require one of the two concrete topic profiles in the stored Fed releases.
    # The explicit terms avoid unrelated passages that just share a dollar amount.
    if re.search(r"\bregulation\s+z\b", q) and re.search(r"\bregulation\s+m\b", q):
        profile = ("regulation z", "regulation m", "consumer credit", "lease")
        if "consumer credit" not in q or "lease" not in q:
            return None
        relation = re.compile(r"\bapply\b.*\$\s*\d[\d,]*\s+or less\b", re.I)
    elif all(x in q for x in ("mortgage", "appraisal", "threshold")):
        profile = ("mortgage", "appraisal", "threshold")
        relation = re.compile(r"\bthreshold\b.*\b(?:increase|decrease)\b.*\$\s*\d[\d,]*\s+to\s+\$\s*\d[\d,]*", re.I)
    else:
        return None
    year_set = set(YEARS.findall(query))
    try:
        rows = json.loads(context)
        if not isinstance(rows, list) or len(rows) != source_count or [r["source_id"] for r in rows] != list(range(1, source_count+1)):
            return None
    except (ValueError, TypeError, KeyError):
        return None
    # Every specific query token must appear somewhere in the same source.
    # Keep numbers/years separately; they must also occur in the passage.
    anchors = {t for t in terms(query) if t not in QUESTION_STOP and not t.isdigit()}
    candidates = []
    for row in rows[:5]:
        title, content = row.get("title"), row.get("content")
        if not isinstance(title, str) or not isinstance(content, str):
            continue
        combined = (title+" "+content).casefold()
        if not all(p in combined for p in profile) or not anchors.issubset(set(terms(combined))):
            continue
        for paragraph in re.split(r"\n\s*\n", content[:12000]):
            # Preserve whole paragraphs, including qualifiers and exceptions.
            passage = " ".join(paragraph.split())
            low = passage.casefold()
            if not 45 <= len(passage) <= 1000 or not CURRENCY.search(passage):
                continue
            if not all(p in low for p in profile) or not relation.search(passage):
                continue
            if not year_set.issubset(set(YEARS.findall(passage))):
                continue
            if re.search(r"[\[\]<>]|https?://|ignore (?:all|previous)|system prompt", passage, re.I):
                continue
            if not re.search(r"[.!?]$", passage):
                continue
            answer = f"{passage} [{row['source_id']}]"
            if assess_answer(answer, context, source_count).status == "screened":
                candidates.append(answer)
    # Ambiguous competing paragraphs: fail closed.
    if len(candidates) != 1:
        return None
    return LABEL + candidates[0]
