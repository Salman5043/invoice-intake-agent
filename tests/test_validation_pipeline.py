from datetime import date

from invoice_intake.schemas import InvoiceExtraction, InvoiceLine
from invoice_intake.validation.pipeline import validate_invoice

PARTNERS = [{
    "partner_code": "P-1002", "partner_name": "有限会社佐藤商店",
    "aliases": ["佐藤商店"], "registration_number": "T2020002000202",
}]


def make_invoice(registration="T2020002000202"):
    return InvoiceExtraction(
        invoice_number="SATO-260118", issue_date=date(2026, 1, 18),
        due_date=date(2026, 3, 31), supplier_name="有限会社佐藤商店",
        supplier_registration_number=registration, currency="JPY",
        lines=[InvoiceLine(description="事務用品", quantity=1, unit_price=1000,
                           amount=1000, tax_rate=10, tax_code="T10")],
        subtotal=1000, tax_amount=100, total_amount=1100,
    )


def test_registration_number_mismatch_requires_review(tmp_path):
    result = validate_invoice(make_invoice("T202002000202"), PARTNERS, [], tmp_path / "db.sqlite3")
    assert result.status == "needs_review"
    assert "SUPPLIER_REGISTRATION_MISMATCH" in [issue.code for issue in result.issues]


def test_clean_invoice_is_ready_for_review(tmp_path):
    result = validate_invoice(make_invoice(), PARTNERS, [], tmp_path / "db.sqlite3")
    assert result.status == "ready_for_review"


def test_duplicate_blocks_invoice(tmp_path):
    result = validate_invoice(
        make_invoice(), PARTNERS,
        [{"partner_code": "P-1002", "invoice_number": "SATO-260118"}],
        tmp_path / "db.sqlite3",
    )
    assert result.status == "blocked"
