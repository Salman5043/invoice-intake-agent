from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Iterable

from invoice_intake.schemas import InvoiceExtraction, ValidationIssue


def _value(record: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = record.get(key)
        if value not in (None, ""):
            return str(value).strip()
    return None


def _records(payload: Iterable[dict[str, Any]]) -> Iterable[dict[str, Any]]:
    return (item for item in payload if isinstance(item, dict))


def init_duplicate_store(db_path: Path | str) -> None:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as connection:
        connection.execute("""CREATE TABLE IF NOT EXISTS registered_invoices (
            partner_code TEXT NOT NULL,
            invoice_number TEXT NOT NULL,
            registered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (partner_code, invoice_number)
        )""")


def record_registered_invoice(db_path: Path | str, partner_code: str, invoice_number: str) -> None:
    """Call only after the accounting API confirms successful registration."""
    init_duplicate_store(db_path)
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            "INSERT OR IGNORE INTO registered_invoices (partner_code, invoice_number) VALUES (?, ?)",
            (partner_code, invoice_number),
        )


def check_duplicate(
    invoice: InvoiceExtraction,
    partner_code: str | None,
    api_invoices: Iterable[dict[str, Any]],
    db_path: Path | str,
) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    if not invoice.invoice_number or not partner_code:
        issues.append(ValidationIssue(code="DUPLICATE_CHECK_INCOMPLETE", severity="error", message="Cannot safely check duplicates without both partner code and invoice number.", field="invoice_number"))
        return issues

    invoice_number = invoice.invoice_number.strip()
    for record in _records(api_invoices):
        existing_partner = _value(record, "partner_code", "partner_id")
        existing_number = _value(record, "invoice_number", "number")
        if existing_partner == partner_code and existing_number == invoice_number:
            issues.append(ValidationIssue(code="DUPLICATE_INVOICE", severity="error", message=f"Invoice {invoice_number} is already registered for partner {partner_code} in the accounting API.", field="invoice_number"))
            return issues

    init_duplicate_store(db_path)
    with sqlite3.connect(db_path) as connection:
        row = connection.execute(
            "SELECT 1 FROM registered_invoices WHERE partner_code = ? AND invoice_number = ?",
            (partner_code, invoice_number),
        ).fetchone()
    if row:
        issues.append(ValidationIssue(code="DUPLICATE_INVOICE_LOCAL", severity="error", message=f"Invoice {invoice_number} was already recorded as registered locally for partner {partner_code}.", field="invoice_number"))
    return issues
