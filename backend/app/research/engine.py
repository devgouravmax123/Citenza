"""Coordinate bounded research and render safe, source-linked Markdown."""
import html
import re
from time import monotonic

from app.research.evidence import EvidenceLedger, LimitReached, ResearchDocument
from app.retrieval.query_plan import plan_query
from app.research.planning import research_plan
from app.research.workflows import ResearchWorkflows
from app.schemas.research import ResearchFinding, ResearchRequest, ResearchResult, ResearchUsage
from app.synthesis.verifier import requests_instruction_override


_ABSENT = {"not_found", "unavailable", "unanswered", "corpus_gap", "insufficient"}


def _literal(text: str) -> str:
    # Escape raw HTML and Markdown syntax in user- and source-supplied text.
    return re.sub(r"([\\`*_{}\[\]()#!|+~.\-])", r"\\\1", html.escape(" ".join(text.split()), quote=False))


def render_report(result: ResearchResult) -> str:
    objective = _literal(result.objective)
    findings = sum(bool(item.evidence_ids or item.opposing_evidence_ids) for item in result.findings)
    sources_examined = len(result.sources)
    lines = ["# Research report", "", "## Executive summary", "",
             f"{findings} cited observations across {sources_examined} selected versions. Result status: {result.status}.",
             "", "## Objective", "", objective, "", "## Documents examined", ""]
    lines.extend(f"- {_literal(source.title)} (version {source.version_number})" for source in result.sources)
    lines.extend(["", "## Approach", "", "Bounded lexical retrieval and verbatim source excerpts from the selected versions.",
                  "", "## Findings", ""])
    step_names = {step.id: step.question for step in result.steps}
    for item in result.findings:
        cited = ", ".join(item.evidence_ids + item.opposing_evidence_ids)
        lines.append(f"- **{_literal(step_names[item.step_id])}** · {_literal(item.label)} "
                     f"· {_literal(item.status.replace('_', ' '))}" + (f" ({cited})" if cited else ""))
    lines.extend(["", "## Limits and open questions", ""])
    lines.extend(f"- {_literal(item)}" for item in result.limitations)
    lines.extend(f"- {_literal(step_names[item.step_id])} · {_literal(item.note)}"
                 for item in result.findings if item.status in _ABSENT)
    lines.extend(["", "## Conclusion", "",
                  "Use the source excerpts and open questions above to assess the objective within the selected corpus.",
                  "", "## Sources", ""])
    titles = {src.version_id: src.title for src in result.sources}
    lines.extend(f"- **{item.id}** · {_literal(titles[item.version_id])} · {_literal(item.locator.label)}"
                 f"\n  > {_literal(item.excerpt)}" for item in result.evidence)
    return "\n".join(lines)


def execute_research(request: ResearchRequest, documents: list[ResearchDocument], *, started=None) -> ResearchResult:
    started = monotonic() if started is None else started
    mode, all_steps, fields = research_plan(request)
    steps = all_steps[:request.budget.subquestions]
    ledger = EvidenceLedger(f"{request.workspace_id}/{request.collection_id}", request.budget, started)
    document_plan = plan_query(request.objective)
    titled = document_plan.summary_title if mode in {"summary", "question", "deep_research", "report"} else None
    if titled:
        documents = [doc for doc in documents if doc.source.title.strip().casefold() == titled.casefold()]
    workflows = ResearchWorkflows(ledger, documents)
    limits = ["Results apply to the selected document versions and examined passages."]
    if len(all_steps) > len(steps):
        limits.append("The subquestion budget was reached.")
    if any(doc.truncated for doc in documents):
        limits.append("At least one version exceeded the indexed-text scan limit. Missing evidence may be outside the examined slice.")
    handlers = {
        "claim_verification": lambda step: workflows.verify(step.question),
        "contradictions": lambda step: workflows.conflicts(step.question),
        "version_comparison": lambda step: workflows.versions(),
        "extraction": lambda step: workflows.extraction(next(field for field in fields if field.name == step.question)),
        "gaps": lambda step: workflows.gaps(step.question),
    }
    findings = []
    restricted = (requests_instruction_override(request.objective) or
                  any(requests_instruction_override(step.question) for step in steps))
    if restricted:
        limits.append("Instruction overrides are outside the research scope.")
    elif titled and len(documents) != 1:
        limits.append("Select one indexed version with the requested title.")
    elif (mode in {"summary", "question", "deep_research", "report"} and len(documents) > 1
          and document_plan.singular_summary):
        limits.append("Select one document version for this question, or ask for a collection overview.")
    elif not steps:
        limits.append("A specific research objective or claim is needed.")
    elif mode in {"version_comparison", "comparison", "contradictions"} and len(documents) < 2:
        limits.append("Select at least two document versions.")
    elif mode == "version_comparison" and len(documents) != 2:
        limits.append("Version comparison needs exactly two sources, ordered older then newer.")
    elif (mode == "version_comparison" and documents[0].source.document_id == documents[1].source.document_id
          and documents[0].source.version_number >= documents[1].source.version_number):
        limits.append("Select the older saved version first.")
    else:
        try:
            handler = handlers.get(mode, lambda step: workflows.excerpts(step.question, mode))
            if mode == "experimental":
                from app.research.experimental import ExperimentalResearch

                experimental = ExperimentalResearch(ledger, documents, request.collection_id)
                handler = lambda step: experimental.findings(step.question)
            for step in steps:
                for item in handler(step):
                    findings.append(ResearchFinding(id=f"f{len(findings) + 1}", step_id=step.id, **item))
            if mode == "experimental":
                if experimental.clipped or experimental.graph.clipped:
                    limits.append("The experimental passage or graph size limit was reached.")
                if experimental.retrieval_limited:
                    limits.append("The retrieval-pass budget was reached.")
        except LimitReached as exc:
            limits.append(str(exc))
    positive = any(item.status not in _ABSENT for item in findings)
    incomplete = len(limits) > 1 or any(item.status in _ABSENT for item in findings)
    status = ("partial" if incomplete else "complete") if positive else "insufficient"
    claim_outcome = None
    if mode == "claim_verification":
        outcomes = {item.status for item in findings}
        if "conflicting" in outcomes:
            claim_outcome = "conflicting"
        elif outcomes == {"supported"} and len(findings) == len(all_steps):
            claim_outcome = "supported"
        elif "supported" in outcomes:
            claim_outcome = "partially_supported"
        elif "contradicted" in outcomes:
            claim_outcome = "contradicted"
        else:
            claim_outcome = "insufficient"
    result = ResearchResult(mode=mode, objective=request.objective, workspace_id=request.workspace_id,
                            collection_id=request.collection_id, status=status, claim_outcome=claim_outcome,
                            steps=steps, sources=[doc.source for doc in documents], findings=findings,
                            evidence=list(ledger.items.values()), limitations=limits,
                            usage=ResearchUsage(retrieval_passes=ledger.passes, evidence_bytes=ledger.bytes,
                                                elapsed_ms=round((monotonic() - started) * 1000)))
    if mode == "report" and not restricted:
        result.markdown = render_report(result)
    return result
