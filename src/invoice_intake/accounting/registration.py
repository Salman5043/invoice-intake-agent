
from __future__ import annotations

from pathlib import Path
from typing import Any

from invoice_intake.accounting.client import AccountingClient
from invoice_intake.schemas import InvoiceExtraction
from invoice_intake.validation.duplicate import record_registered_invoice
from invoice_intake.validation.pipeline import ValidationDecision


class RegistrationNotAllowed(RuntimeError):
    """Raised when an invoice does not satisfy registration requirements."""


def build_accounting_payload(
    invoice: InvoiceExtraction,
    partner_code: str,
) -> dict[str, Any]:
    if not partner_code or not partner_code.strip():
        raise RegistrationNotAllowed("Accounting partner code is missing.")

    if not invoice.invoice_number:
        raise RegistrationNotAllowed("Invoice number is missing.")

    if not invoice.issue_date:
        raise RegistrationNotAllowed("Issue date is missing.")

    if not invoice.due_date:
        raise RegistrationNotAllowed("Due date is missing.")

    if invoice.due_date < invoice.issue_date:
        raise RegistrationNotAllowed("Due date cannot be before issue date.")

    if invoice.currency != "JPY":
        raise RegistrationNotAllowed("Only JPY invoices can be registered.")

    if not invoice.lines:
        raise RegistrationNotAllowed("Invoice has no line items.")

    if invoice.subtotal is None:
        raise RegistrationNotAllowed("Subtotal is missing.")

    if invoice.tax_amount is None:
        raise RegistrationNotAllowed("Tax amount is missing.")

    if invoice.total_amount is None:
        raise RegistrationNotAllowed("Total amount is missing.")

    lines = []

    for index, line in enumerate(invoice.lines, start=1):
        if not line.description or not line.description.strip():
            raise RegistrationNotAllowed(
                f"Description is missing from line {index}."
            )

        if not line.unit or not line.unit.strip():
            raise RegistrationNotAllowed(
                f"Unit is missing from line {index}. "
                "The original accounting API requires a non-empty unit. "
                "Correct it using the source invoice before registration."
            )

        if not line.tax_code:
            raise RegistrationNotAllowed(
                f"Tax code is missing from line {index}."
            )

        lines.append({
            "description": line.description,
            "quantity": line.quantity,
            "unit": line.unit.strip(),
            "unit_price": line.unit_price,
            "amount": line.amount,
            "tax_code": line.tax_code,
        })

    return {
        "partner_code": partner_code,
        "invoice_number": invoice.invoice_number,
        "issue_date": invoice.issue_date.isoformat(),
        "due_date": invoice.due_date.isoformat(),
        "currency": invoice.currency,
        "lines": lines,
        "subtotal": invoice.subtotal,
        "tax_amount": invoice.tax_amount,
        "total_amount": invoice.total_amount,
    }


def register_validated_invoice(
    invoice: InvoiceExtraction,
    decision: ValidationDecision,
    accounting: AccountingClient,
    db_path: Path | str,
    *,
    approved_by_human: bool,
) -> dict[str, Any]:
    if not approved_by_human:
        raise RegistrationNotAllowed(
            "Human approval is required before registration."
        )

    if decision.status == "blocked":
        raise RegistrationNotAllowed(
            "A blocked invoice cannot be registered."
        )

    if decision.status not in {"ready_for_review", "needs_review"}:
        raise RegistrationNotAllowed(
            f"Unsupported validation status: {decision.status}."
        )

    if not decision.financial_valid:
        raise RegistrationNotAllowed(
            "Financial validation failed; invoice cannot be registered."
        )

    if not decision.partner_code:
        raise RegistrationNotAllowed(
            "A matched accounting partner is required."
        )

    payload = build_accounting_payload(
        invoice,
        decision.partner_code,
    )

    # The original accounting API is authoritative for duplicate checks.
    registered = accounting.create_invoice(payload)

    # Update the local duplicate ledger only after API success.
    record_registered_invoice(
        db_path,
        decision.partner_code,
        invoice.invoice_number or "",
    )

    return registered
