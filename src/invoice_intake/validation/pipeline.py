from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Literal
from pydantic import BaseModel, Field

from invoice_intake.schemas import InvoiceExtraction, ValidationIssue
from invoice_intake.validation.dates import validate_dates
from invoice_intake.validation.duplicate import check_duplicate
from invoice_intake.validation.financial import validate_financials
from invoice_intake.validation.supplier import match_supplier


class ValidationDecision(BaseModel):
    status: Literal["ready_for_review", "needs_review", "blocked"]
    partner_code: str | None = None
    partner_name: str | None = None
    financial_valid: bool
    issues: list[ValidationIssue] = Field(default_factory=list)

    @property
    def can_register_after_approval(self) -> bool:
        return self.status == "ready_for_review"


def validate_invoice(
    invoice: InvoiceExtraction,
    partners: Iterable[dict[str, Any]],
    existing_invoices: Iterable[dict[str, Any]],
    db_path: Path | str,
) -> ValidationDecision:
    financial = validate_financials(invoice)
    supplier = match_supplier(invoice, partners)
    date_issues = validate_dates(invoice)
    duplicate_issues = check_duplicate(invoice, supplier.partner_code, existing_invoices, db_path)

    issues = [*financial.issues, *(supplier.issues or []), *date_issues, *duplicate_issues]
    hard_block_codes = {
        "NO_LINE_ITEMS", "SUBTOTAL_MISMATCH", "TAX_MISMATCH", "TOTAL_MISMATCH",
        "UNSUPPORTED_CURRENCY", "SUPPLIER_NAME_MISSING", "SUPPLIER_NOT_FOUND",
        "SUPPLIER_MATCH_AMBIGUOUS", "ISSUE_DATE_MISSING", "DUE_DATE_MISSING",
        "DUE_DATE_BEFORE_ISSUE_DATE", "DUPLICATE_CHECK_INCOMPLETE",
        "DUPLICATE_INVOICE", "DUPLICATE_INVOICE_LOCAL",
    }
    if any(issue.severity == "error" or issue.code in hard_block_codes for issue in issues):
        status: Literal["ready_for_review", "needs_review", "blocked"] = "blocked"
    elif issues:
        status = "needs_review"
    else:
        status = "ready_for_review"

    return ValidationDecision(
        status=status,
        partner_code=supplier.partner_code,
        partner_name=supplier.partner_name,
        financial_valid=financial.valid,
        issues=issues,
    )
