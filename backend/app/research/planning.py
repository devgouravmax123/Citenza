"""Bounded, explainable routing over the original research request."""
import re

from app.retrieval.query_plan import plan_query
from app.retrieval.tokenizer import tokenize_text
from app.grounding.relevance import STOP_WORDS, QUESTION_FRAMING_TERMS
from app.schemas.research import ResearchField, ResearchRequest, ResearchStep


_ROUTES = (
    ("version_comparison", r"\b(?:compare|diff)\b.*\bversions?\b"),
    ("claim_verification", r"^\s*(?:verify|check|assess) (?:the )?claim\b|^\s*is it true that\b"),
    ("contradictions", r"^\s*(?:find|identify|investigate|show)\b.*\b(?:contradictions?|inconsistencies?|conflicts?)\b"),
    ("extraction", r"^\s*extract\b"),
    ("gaps", r"\b(?:research gaps?|future work|unanswered questions)\b"),
    ("report", r"\b(?:write|prepare|generate|draft)\b.*\breport\b"),
    ("deep_research", r"^\s*(?:investigate|research)\b"),
)
_CLAIM_PREFIX = re.compile(r"^\s*(?:(?:verify|check|assess) (?:the )?claim\s*[:–-]?|is it true that)\s*", re.I)
_CLAUSES = re.compile(r"(?:;|\band\b)\s*(?=(?:(?:for|in|under) [^,]{2,80},\s*)?[\w /-]{2,90}?\s+(?:is|equals|must|means)\b)", re.I)
_DIMENSIONS = ("Research objective", "Methodology", "Reported results", "Limitations")
_TECHNICAL_DIMENSIONS = ("Assumptions", "Equation", "Variable definitions", "Numerical results", "Limitations")
_DEFAULT_FIELDS = (ResearchField(name="Deadline", kind="date"),
                   ResearchField(name="Requirements", kind="requirement"),
                   ResearchField(name="Limitations"))
_DIMENSION_TERMS = {
    "research objective": "objective aim purpose goal investigate",
    "methodology": "method methodology experimental experiment data dataset setup",
    "reported results": "result results finding measured outcome",
    "numerical results": "numeric numerical result measured dataset experiment",
    "limitations": "limitation limitations limited cannot constraint",
    "assumptions": "assumption assumptions assume assumed theorem hypothesis",
    "equation": "equation",
    "variable definitions": "variable denotes represents definition defined",
    "requirements": "must shall required requirement requirements",
}
_SKIP = STOP_WORDS | QUESTION_FRAMING_TERMS | {"tell", "compare", "show", "report", "find", "discuss", "investigate", "research"}


def terms(text: str) -> set[str]:
    return {t for t in tokenize_text(text) if t not in _SKIP and len(t) > 1}


def dimension_terms(label: str) -> set[str]:
    return terms(_DIMENSION_TERMS.get(label.casefold(), label))


def research_plan(request: ResearchRequest):
    planned = plan_query(request.objective)
    mode = request.mode
    if mode == "auto" and planned.intent == "summary":
        mode = "summary"
    elif mode == "auto":
        automatic = {"comparison": "comparison", "multi_part": "deep_research"}
        mode = next((action for action, pattern in _ROUTES if re.search(pattern, request.objective, re.I)),
                    automatic.get(planned.intent, "question"))
    fields = request.fields or list(_DEFAULT_FIELDS)
    if mode == "claim_verification":
        claim = _CLAIM_PREFIX.sub("", request.objective).strip()
        labels = [part.strip() for part in _CLAUSES.split(claim) if part.strip()]
    elif mode in {"comparison", "gaps"}:
        technical = re.search(r"\b(?:equations?|mathematical|theorems?|numerical)\b", request.objective, re.I)
        labels = request.dimensions or list(_TECHNICAL_DIMENSIONS if technical else _DIMENSIONS)
    elif mode == "extraction":
        labels = [field.name for field in fields]
    elif mode == "version_comparison":
        labels = ["Changes between the selected versions"]
    elif mode == "contradictions":
        labels = [request.objective.strip() or "Check comparable source statements"]
    elif mode == "summary":
        labels = [request.objective.strip() or "Summarize the selected documents"]
    elif mode == "experimental" and re.match(r"^\s*(?:calculate|evaluate|equivalence)\s*:", request.objective, re.I):
        labels = [request.objective.strip()]
    else:
        labels = request.dimensions or planned.parts or (request.objective.strip(),)
    labels = list(dict.fromkeys(label for label in labels if label))
    return mode, [ResearchStep(id=f"s{index}", question=label) for index, label in enumerate(labels, 1)], fields
