from datetime import date

import pytest

from invoice_intake.accounting.registration import (
    RegistrationNotAllowed,
    build_accounting_payload,
    register_validated_invoice,
)
from invoice_intake.schemas import InvoiceExtraction, InvoiceLine
from invoice_intake.validation.duplicate import check_duplicate
from invoice_intake.validation.pipeline import ValidationDecision


class FakeAccountingClient:
    def __init__(self, result=None, error=None):
        self.result = result or {"id": 17, "invoice_number": "TEST-17"}
        self.error = error
        self.payload = None

    def create_invoice(self, payload):
        self.payload = payload
        if self.error:
            raise self.error
        return self.result


def make_invoice():
    return InvoiceExtraction(
        invoice_number="TEST-17",
        issue_date=date(2026, 12, 1),
        due_date=date(2026, 12, 31),
        supplier_name="有限会社佐藤商店",
        supplier_registration_number="T2020002000202",
        currency="JPY",
        lines=[InvoiceLine(
            description="Office supplies", quantity=2, unit="set",
            unit_price=1000, amount=2000, tax_rate=10, tax_code="T10",
        )],
        subtotal=2000, tax_amount=200, total_amount=2200,
    )


def make_decision(status="ready_for_review"):
    return ValidationDecision(
        status=status, partner_code="P-1002",
        partner_name="有限会社佐藤商店", financial_valid=True,
    )


def test_payload_maps_invoice_to_accounting_contract():
    payload = build_accounting_payload(make_invoice(), "P-1002")
    assert payload["partner_code"] == "P-1002"
    assert payload["lines"][0]["tax_code"] == "T10"
    assert payload["total_amount"] == 2200


def test_registration_requires_human_approval(tmp_path):
    client = FakeAccountingClient()
    with pytest.raises(RegistrationNotAllowed, match="Human approval"):
        register_validated_invoice(
            make_invoice(), make_decision(), client, tmp_path / "db.sqlite3",
            approved_by_human=False,
        )
    assert client.payload is None


def test_blocked_invoice_cannot_be_registered_even_if_approved(tmp_path):
    client = FakeAccountingClient()
    with pytest.raises(RegistrationNotAllowed, match="blocked"):
        register_validated_invoice(
            make_invoice(), make_decision("blocked"), client, tmp_path / "db.sqlite3",
            approved_by_human=True,
        )
    assert client.payload is None


def test_needs_review_can_register_only_after_explicit_approval(tmp_path):
    db_path = tmp_path / "db.sqlite3"
    client = FakeAccountingClient()
    registered = register_validated_invoice(
        make_invoice(), make_decision("needs_review"), client, db_path,
        approved_by_human=True,
    )
    assert registered["id"] == 17
    assert client.payload["invoice_number"] == "TEST-17"
    duplicate_issues = check_duplicate(make_invoice(), "P-1002", [], db_path)
    assert duplicate_issues[0].code == "DUPLICATE_INVOICE_LOCAL"


def test_missing_tax_code_prevents_payload_creation():
    invoice = make_invoice()
    invoice.lines[0].tax_code = None
    with pytest.raises(RegistrationNotAllowed, match="Tax code is missing"):
        build_accounting_payload(invoice, "P-1002")


def test_local_record_is_not_written_when_api_post_fails(tmp_path):
    from invoice_intake.accounting.client import AccountingAPIError

    db_path = tmp_path / "db.sqlite3"
    client = FakeAccountingClient(error=AccountingAPIError("API failure", status_code=500))
    with pytest.raises(AccountingAPIError):
        register_validated_invoice(
            make_invoice(), make_decision(), client, db_path,
            approved_by_human=True,
        )
    assert check_duplicate(make_invoice(), "P-1002", [], db_path) == []


def test_financially_invalid_invoice_cannot_be_registered(tmp_path):
    client = FakeAccountingClient()

    decision = make_decision()
    decision.financial_valid = False

    with pytest.raises(
        RegistrationNotAllowed,
        match="Financial validation failed",
    ):
        register_validated_invoice(
            make_invoice(),
            decision,
            client,
            tmp_path / "db.sqlite3",
            approved_by_human=True,
        )

    assert client.payload is None


def test_missing_unit_prevents_payload_creation():
    invoice = make_invoice()
    invoice.lines[0].unit = None

    with pytest.raises(
        RegistrationNotAllowed,
        match="Unit is missing from line 1",
    ):
        build_accounting_payload(invoice, "P-1002")


def test_empty_unit_prevents_api_registration(tmp_path):
    invoice = make_invoice()
    invoice.lines[0].unit = "   "

    client = FakeAccountingClient()

    with pytest.raises(
        RegistrationNotAllowed,
        match="Unit is missing from line 1",
    ):
        register_validated_invoice(
            invoice,
            make_decision(),
            client,
            tmp_path / "db.sqlite3",
            approved_by_human=True,
        )

    assert client.payload is None
