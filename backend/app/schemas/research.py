"""Versioned contracts for private, corpus-bounded research."""
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.source_locator import SourceLocator

ResearchMode = Literal[
    "auto", "question", "summary", "deep_research", "comparison", "claim_verification",
    "contradictions", "version_comparison", "extraction", "gaps", "report", "experimental",
]
FieldKind = Literal["text", "entity", "date", "quantity", "definition", "requirement", "reference"]
SourceId = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_.-]+$", max_length=96)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=90)]


class ResearchModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourceSelection(ResearchModel):
    document_id: SourceId = Field(max_length=64)
    version_id: SourceId | None = None


class ResearchField(ResearchModel):
    name: Label
    kind: FieldKind = "text"


class ResearchBudget(ResearchModel):
    subquestions: int = Field(4, ge=1, le=6, strict=True)
    retrieval_passes: int = Field(12, ge=1, le=24, strict=True)
    evidence_items: int = Field(20, ge=1, le=30, strict=True)
    evidence_bytes: int = Field(18000, ge=512, le=24000, strict=True)
    time_ms: int = Field(4000, ge=250, le=5000, strict=True)


class ResearchRequest(ResearchModel):
    workspace_id: UUID | None = None
    collection_id: SourceId = Field(max_length=96)
    objective: str = Field("", max_length=1000)
    mode: ResearchMode = "auto"
    sources: list[SourceSelection] = Field(default_factory=list, max_length=4)
    dimensions: list[Label] = Field(default_factory=list, max_length=6)
    fields: list[ResearchField] = Field(default_factory=list, max_length=6)
    budget: ResearchBudget = Field(default_factory=ResearchBudget)

    @model_validator(mode="after")
    def check_scope(self):
        if self.mode == "version_comparison" and len(self.sources) != 2:
            raise ValueError("Choose an older and a newer version.")
        if len({(ref.document_id, ref.version_id) for ref in self.sources}) != len(self.sources):
            raise ValueError("Select each source once.")
        if not self.objective.strip() and self.mode in {"auto", "question", "deep_research", "claim_verification", "report", "experimental"}:
            raise ValueError("Enter a research objective.")
        return self


class ResearchSource(ResearchModel):
    document_id: str
    version_id: str
    title: str
    version_number: int
    is_latest: bool
    sha256: str | None = None
    issue_date: date | None = None
    effective_date: date | None = None


class ResearchCatalog(ResearchModel):
    sources: list[ResearchSource]
    more: bool = False


class ResearchReferenceCheck(ResearchModel):
    workspace_id: UUID | None = None
    collection_id: SourceId = Field(max_length=96)
    sources: list[SourceSelection] = Field(min_length=1, max_length=4)
    historical: bool = False

    @model_validator(mode="after")
    def require_versions(self):
        if any(source.version_id is None for source in self.sources):
            raise ValueError("Provide the exact version of each source.")
        return self


class ResearchEvidence(ResearchModel):
    id: str
    document_id: str
    version_id: str
    chunk_id: str
    excerpt: str
    locator: SourceLocator
    element_type: str
    method: Literal["lexical", "source_order", "version_diff", "graph", "hierarchy", "structured"]
    figure_region: SourceLocator | None = Field(None, exclude_if=lambda region: region is None)
    start_char: int
    end_char: int


class ResearchStep(ResearchModel):
    id: str
    question: str


class ResearchFinding(ResearchModel):
    id: str
    step_id: str
    status: Literal[
        "source_excerpt", "supported", "contradicted", "partially_supported", "conflicting",
        "insufficient", "not_found", "unavailable", "direct_conflict", "apparent_conflict",
        "different_scope", "superseded", "incomparable", "added", "removed", "modified",
        "reordered", "extracted", "calculated", "author_stated_gap", "corpus_gap", "unanswered",
    ]
    label: str
    note: str = ""
    version_id: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    opposing_evidence_ids: list[str] = Field(default_factory=list)
    value: str | None = None
    original_unit: str | None = None
    change_type: Literal["section", "text", "number", "date", "requirement", "definition", "table", "equation", "order"] | None = None


class ResearchUsage(ResearchModel):
    retrieval_passes: int
    evidence_bytes: int
    elapsed_ms: int
    provider_requests: Literal[0] = 0
    provider_tokens: Literal[0] = 0


class ResearchResult(ResearchModel):
    schema_version: Literal["research_v1"] = "research_v1"
    mode: ResearchMode
    objective: str
    workspace_id: UUID
    collection_id: str
    status: Literal["complete", "partial", "insufficient"]
    claim_outcome: Literal["supported", "contradicted", "partially_supported", "conflicting", "insufficient"] | None = None
    steps: list[ResearchStep]
    sources: list[ResearchSource]
    findings: list[ResearchFinding]
    evidence: list[ResearchEvidence]
    limitations: list[str]
    markdown: str | None = None
    usage: ResearchUsage
