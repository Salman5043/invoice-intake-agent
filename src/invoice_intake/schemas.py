from datetime import date
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class InvoiceLine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: str = Field(min_length=1)
    quantity: int | None = None
    unit: str | None = None
    unit_price: int | None = None
    amount: int
    tax_rate: Literal[8, 10] | None = None
    tax_code: Literal["T08", "T10"] | None = None
    evidence: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def infer_tax_code(self):
        if self.tax_code is None and self.tax_rate is not None:
            self.tax_code = "T08" if self.tax_rate == 8 else "T10"
        if self.tax_rate is None and self.tax_code is not None:
            self.tax_rate = 8 if self.tax_code == "T08" else 10
        return self


class InvoiceExtraction(BaseModel):
    """AI extraction contract. Evidence and confidence are advisory, not proof."""
    model_config = ConfigDict(extra="forbid")
    invoice_number: str | None = None
    issue_date: date | None = None
    due_date: date | None = None
    supplier_name: str | None = None
    supplier_registration_number: str | None = None
    currency: str = "JPY"
    lines: list[InvoiceLine] = Field(default_factory=list)
    subtotal: int | None = None
    tax_amount: int | None = None
    total_amount: int | None = None
    notes: list[str] = Field(default_factory=list)
    field_evidence: dict[str, str] = Field(default_factory=dict)
    field_confidence: dict[str, float] = Field(default_factory=dict)

    @field_validator("currency")
    @classmethod
    def currency_is_jpy(cls, value: str) -> str:
        return value.upper()


class DocumentPage(BaseModel):
    page_number: int
    text: str = ""
    image_path: str | None = None
    extraction_method: Literal["text_layer", "rendered_image", "image_file"]


class IngestedDocument(BaseModel):
    filename: str
    file_type: str
    pages: list[DocumentPage]
    warnings: list[str] = Field(default_factory=list)


class ValidationIssue(BaseModel):
    code: str
    severity: Literal["error", "warning", "info"]
    message: str
    field: str | None = None


class ValidationResult(BaseModel):
    valid: bool
    issues: list[ValidationIssue] = Field(default_factory=list)
    calculated_subtotal: int | None = None
    calculated_tax: int | None = None
    calculated_total: int | None = None

    @property
    def requires_review(self) -> bool:
        return bool(self.issues)
