"""Original synthetic sources. No uploaded document text is used in this suite."""
from uuid import uuid4

import pytest

from app.grounding.relevance import filter_relevant_candidates
from app.retrieval.service import RetrievalService
from app.research.engine import execute_research
from app.retrieval.bm25 import BM25Index
from app.retrieval.document_intent import document_focus
from app.retrieval.query_plan import plan_query
from app.schemas.document import DocumentRecord
from app.schemas.research import ResearchRequest
from evaluation.phase8_research import fixture


@pytest.mark.parametrize(("question", "intent"), [
    ("What is this research paper about?", "overview"),
    ("Could you summarize this study?", "overview"),
    ("What did the authors find?", "findings"),
    ("What are the research objectives?", "objectives"),
    ("How was the study conducted?", "methodology"),
    ("What is novel about this paper?", "contributions"),
    ("What does the paper conclude?", "conclusions"),
    ("What about its limitations?", "limitations"),
    ("What future work did the authors propose?", "future_work"),
    ("Explain this document in plain English.", "plain"),
    ("What about its limitations?\nEarlier question: What is this report about?", "limitations"),
    ("What about its limitations?\nEarlier question: What was tested in Peru?", None),
    ("What were the findings in Peru after 2024?", None),
    ("What is the maximum storage temperature?", None),
    ("Summarize this report except for the pilot trials.", None),
])
def test_whole_question_intent(question, intent):
    assert document_focus(question) == intent
    assert (plan_query(question).intent == "summary") == bool(intent)


@pytest.mark.parametrize(("domain", "question", "heading", "sentence"), [
    ("math", "What is the main contribution?", "Contributions",
     "A finite coloring suffices for every graph in the restricted family."),
    ("computing", "What are the main findings?", "Results",
     "The revised scheduler reduced queue stalls under sustained load."),
    ("biology", "How was the study conducted?", "Methods",
     "Observers counted flowering plants along fixed transects each week."),
    ("regulation", "What is the purpose of this document?", "Purpose",
     "Licensed operators must retain inspection records throughout the review period."),
    ("manual", "What about its limitations?", "Limitations",
     "The calibration procedure applies only to indoor test equipment."),
    ("biology", "What future work did the authors propose?", "Future work",
     "Additional sampling across mountain habitats would test the observed pattern."),
    ("math", "What does this paper conclude?", "Conclusion",
     "The bound holds for every connected graph with odd diameter."),
])
def test_structural_selection_in_both_workflows(domain, question, heading, sentence):
    doc = fixture(domain, 1, "The publisher maintains a catalogue of methods and limitations described elsewhere.", sentence)
    doc.chunks[1].metadata["section_heading"] = heading
    meta = DocumentRecord(document_id=domain, title=domain, sha256="1"*64, pdf_path="fixture.pdf",
                          source_url="https://example.test")
    index = BM25Index().build_from_chunks(doc.chunks, {domain: meta})
    assert [item.text for item in index.overview(question, 3, None).results] == [sentence]
    request = ResearchRequest(workspace_id=uuid4(), collection_id="synthetic", objective=question, sources=[{"document_id": domain}])
    for mode in ("auto", "deep_research"):
        report = execute_research(request.model_copy(update={"mode": mode}), [doc])
        assert [item.excerpt for item in report.evidence] == [sentence]
    absent = "What is the methodology?" if heading != "Methods" else "What is the conclusion?"
    assert not index.overview(absent, 5, None).results
    assert not execute_research(request.model_copy(update={"objective": absent}), [doc]).evidence


def test_research_ambiguous_reference_requires_selection():
    docs = [fixture(name, 1, "This study examines optical drift under repeated measurement.") for name in ("a", "b")]
    request = ResearchRequest(workspace_id=uuid4(), collection_id="fixture", objective="What is this research paper about?",
                              sources=[{"document_id": doc.source.document_id} for doc in docs])
    for mode in ("auto", "question", "deep_research", "summary"):
        result = execute_research(request.model_copy(update={"mode": mode}), docs)
        assert result.status == "insufficient" and not result.evidence
        assert any("Select one document" in note for note in result.limitations)


def test_production_question_reproduces_the_relevance_failure_on_ordinary_bm25():
    question = "What is this research paper about?"
    source = fixture("ceramic", 1, "This guide examines thermal drift in ceramic sensors.")
    meta = DocumentRecord(document_id="ceramic", title="Ceramic probes", sha256="2"*64, pdf_path="fixture.pdf",
                          source_url="https://example.test")
    index = BM25Index().build_from_chunks(source.chunks, {"ceramic": meta})
    candidates = index.search(RetrievalService.preprocess_query(question)).results
    relevant, _, assessments = filter_relevant_candidates(question, candidates, "general_static")
    assert candidates and not relevant
    assert assessments[0].decision_code.value == "INSUFFICIENT_RELEVANCE"
    assert index.overview(question, 1, None).results[0].chunk_id == source.chunks[0].chunk_id


def test_simple_language_routes_to_accessible_evidence():
    source = fixture("optics", 1, "Abstract Temperature gradients induce changes in probe impedance.",
                     "The probe gives different readings as the room warms up.")
    source.chunks[1].metadata["section_heading"] = "Plain language summary"
    question = "Explain this paper in simple terms."
    request = ResearchRequest(workspace_id=uuid4(), collection_id="synthetic", objective=question,
                              sources=[{"document_id": "optics"}])
    assert execute_research(request, [source]).evidence[0].excerpt == source.chunks[1].text

def test_plain_language_provider_receives_original_question_and_verified_source():
    from app.schemas.safety_gate import AnswerDisposition, ValidatedExcerptItem
    from app.schemas.synthesis import ClaimCitation, SynthesisOutput
    from app.synthesis.service import SynthesisService

    question = "Explain this paper in plain English."
    source = "In indoor tests, the probe gave different readings as the room warmed up."
    excerpt = ValidatedExcerptItem(excerpt_id="e1", source_chunk_id="c1", document_id="probe", page_start=1,
                                   page_end=1, excerpt_text=source, regulatory_status="UNRESOLVED",
                                   status_reason="Synthetic fixture", collection_id="fixture")

    class OfflineProvider:
        def synthesize(self, payload):
            assert payload.query == question
            assert [(item.chunk_id, item.text) for item in payload.evidence_items] == [("c1", source)]
            return SynthesisOutput(status="FULLY_ANSWERED", answer=source,
                                   claims=[ClaimCitation(claim_text=source, supporting_chunk_ids=["c1"])])

    output = SynthesisService(OfflineProvider()).synthesize_answer(
        question, [excerpt], AnswerDisposition.QUALIFIED_HISTORICAL_EXCERPTS, [],
        collection_id="fixture", policy_type="general_static",
    )
    assert output.status.value == "FULLY_ANSWERED" and output.claims[0].supporting_chunk_ids == ["c1"]
