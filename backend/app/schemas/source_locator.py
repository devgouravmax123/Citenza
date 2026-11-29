"""Authoritative coordinates for structured citations. Coordinates are never model-generated."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SourceLocator(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    format: Literal["pdf", "txt", "md", "csv", "docx", "pptx", "xlsx"]
    label: str = Field(min_length=1, max_length=180)
    page: int | None = Field(None, ge=1)
    start: int | None = Field(None, ge=1)
    end: int | None = Field(None, ge=1)
    sheet: str | None = Field(None, max_length=80)
    cells: str | None = Field(None, max_length=80)
    bbox: tuple[float, float, float, float] | None = None
    method: Literal["native", "ocr", "structured_cells", "caption"] = "native"
    confidence: float | None = Field(None, ge=0, le=100)
    limitation: str | None = Field(None, max_length=240)

    @model_validator(mode="after")
    def verify_coordinates(self):
        if (self.format == "pdf") != (self.page is not None):
            raise ValueError("Only a physical PDF location has a page number.")
        if self.start and self.end and self.end < self.start:
            raise ValueError("The source range is reversed.")
        if self.bbox and (self.bbox[2] < self.bbox[0] or self.bbox[3] < self.bbox[1]):
            raise ValueError("The source box is reversed.")
        return self


def locator_from_metadata(metadata: dict) -> SourceLocator | None:
    value = metadata.get("source_locator")
    return SourceLocator.model_validate(value) if isinstance(value, dict) else None
