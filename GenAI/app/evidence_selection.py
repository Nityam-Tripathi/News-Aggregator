"""General evidence-bound correction, with exact source-span validation.

Model selection is a relevance heuristic, not a semantic entailment oracle.
Return complete, labeled source paragraphs; never rewrite selected text.
"""
import json
import re
from dataclasses import dataclass
from .answer_quality import assess_answer, terms, numbers

LABEL = "Relevant source excerpt (rather than a verified generated answer):\n\n"
MAX_CANDIDATES = 12
MAX_SOURCE_CHARS = 12000
MAX_PARAGRAPH_CHARS = 1400
QUERY_STOP = set("what which who whom when where why how much many long does do did were will would could should please tell me give explain describe summarize report latest recent exact according question release released published announcement announced generally previous new old changes change compared comparison effect take takes took amount amounts value values date dates percentage percent number numbers used using use applies applicable apply remained remain covered cover type types".split())
QUESTION_RISK = re.compile(r"\b(?:not|never|except|excluding|unless|without|forecast|predict|versus|compare|difference|hypothetical)\b", re.I)
UNSAFE_TEXT = re.compile(r"[\[\]<>]|https?://|ignore (?:all|previous)|system prompt", re.I)
YEAR = re.compile(r"\b(?:19|20)\d{2}\b")

def normalized_terms(value):
    # Small inflection normalization, not entity or synonym expansion.
    result=set()
    for word in terms(value):
        if len(word)>4 and word.endswith("ies"):
            word=word[:-3]+"y"
        elif len(word)>4 and word.endswith("s") and not word.endswith(("ss","us","is")):
            word=word[:-1]
        result.add(word)
    return result

QUERY_STOP_NORMALIZED = normalized_terms(" ".join(QUERY_STOP))

@dataclass(frozen=True)
class Passage:
    passage_id: int
    source_id: int
    text: str

def sentence_units(paragraph):
    # Split only on sentence-ending punctuation followed by whitespace.
    # Do not split decimals, thousands, or hyphenated dates.
    return [x.strip() for x in re.split(r"(?<=[.!?])\s+",paragraph) if x.strip()]

def passage_candidates(query, context, source_count, issues):
    if not issues or not all(re.fullmatch(r"claim_\d+:weak_evidence_order", issue) for issue in issues):
        return []
    if QUESTION_RISK.search(query) or len(query)>500:
        return []
    anchors={t for t in normalized_terms(query)-QUERY_STOP_NORMALIZED if not t.isdigit()}
    if len(anchors)<2:
        return []
    requested_years=set(YEAR.findall(query))
    requested_numbers=numbers(query)
    try:
        rows=json.loads(context)
        if (not isinstance(rows,list) or len(rows)!=source_count or len(rows)>5
                or [row["source_id"] for row in rows]!=list(range(1,source_count+1))):
            return []
    except (ValueError,TypeError,KeyError):
        return []
    ranked=[]
    for row in rows:
        title,content=row.get("title"),row.get("content")
        if not isinstance(title,str) or not isinstance(content,str):
            continue
        # All specific anchors and explicit numbers must occur in one source.
        # Do not stitch unrelated articles together.
        full=title+" "+content[:MAX_SOURCE_CHARS]
        if not anchors.issubset(normalized_terms(full)) or not requested_numbers.issubset(numbers(full)):
            continue
        for raw in re.split(r"\n\s*\n",content[:MAX_SOURCE_CHARS]):
            paragraph=" ".join(raw.split())
            if not 40<=len(paragraph)<=MAX_PARAGRAPH_CHARS or UNSAFE_TEXT.search(paragraph):
                continue
            if not re.search(r"[.!?]$",paragraph):
                continue
            if requested_years and not requested_years.issubset(set(YEAR.findall(paragraph))):
                continue
            units=sentence_units(paragraph)
            matched=max((len(anchors & normalized_terms(s)) for s in units),default=0)
            total=len(anchors & normalized_terms(paragraph))
            if matched<2 or total/max(1,len(anchors))<0.40:
                continue
            # A whole paragraph (not an isolated clause) keeps nearby exceptions.
            # Never accept a new generated paraphrase or lower existing checks.
            candidate=f"{paragraph} [{row['source_id']}]"
            if assess_answer(candidate,context,source_count).status!="screened":
                continue
            ranked.append((total,matched,row["source_id"],paragraph))
    ranked.sort(key=lambda x:(-x[0],-x[1],x[2],x[3]))
    unique=[]
    seen=set()
    for _,_,source_id,paragraph in ranked:
        identity=(source_id,paragraph)
        if identity not in seen:
            seen.add(identity)
            unique.append(Passage(len(unique)+1,source_id,paragraph))
        if len(unique)>=MAX_CANDIDATES:
            break
    return unique

def selected_excerpt(raw_selection,candidates,context,source_count):
    """Accept exactly one listed ID or abstain. Model cannot supply answer text."""
    try:
        selection=json.loads(raw_selection)
        if not isinstance(selection,dict) or set(selection)!={"passage_id"}:
            return None
        ident=selection["passage_id"]
        if type(ident) is not int or ident<1:
            return None
        passage=next((p for p in candidates if p.passage_id==ident),None)
        if passage is None:
            return None
        rows=json.loads(context)
        if len(rows)!=source_count or not 1<=passage.source_id<=source_count:
            return None
        source=rows[passage.source_id-1]
        if source["source_id"]!=passage.source_id:
            return None
        exact={" ".join(p.split()) for p in re.split(r"\n\s*\n",source["content"][:MAX_SOURCE_CHARS])}
        if passage.text not in exact or UNSAFE_TEXT.search(passage.text):
            return None
        answer=f"{passage.text} [{passage.source_id}]"
        if assess_answer(answer,context,source_count).status!="screened":
            return None
        return LABEL+answer
    except (ValueError,TypeError,KeyError,AttributeError):
        return None
