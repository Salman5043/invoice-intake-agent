from datetime import date

from invoice_intake.schemas import InvoiceExtraction
from invoice_intake.validation.dates import validate_dates
from invoice_intake.validation.duplicate import check_duplicate, record_registered_invoice


def test_due_date_before_issue_date_is_flagged():
    invoice = InvoiceExtraction(issue_date=date(2026, 2, 2), due_date=date(2026, 2, 1))
    assert validate_dates(invoice)[0].code == "DUE_DATE_BEFORE_ISSUE_DATE"


def test_missing_due_date_is_flagged():
    invoice = InvoiceExtraction(issue_date=date(2026, 2, 2))
    assert "DUE_DATE_MISSING" in [issue.code for issue in validate_dates(invoice)]


def test_duplicate_found_in_accounting_api(tmp_path):
    invoice = InvoiceExtraction(invoice_number="SATO-260118")
    issues = check_duplicate(
        invoice, "P-1002", [{"partner_code": "P-1002", "invoice_number": "SATO-260118"}],
        tmp_path / "test.sqlite3",
    )
    assert issues[0].code == "DUPLICATE_INVOICE"


def test_duplicate_found_in_local_registration_store(tmp_path):
    db_path = tmp_path / "test.sqlite3"
    record_registered_invoice(db_path, "P-1002", "SATO-260118")
    invoice = InvoiceExtraction(invoice_number="SATO-260118")
    issues = check_duplicate(invoice, "P-1002", [], db_path)
    assert issues[0].code == "DUPLICATE_INVOICE_LOCAL"
