from invoice_intake.schemas import InvoiceExtraction, InvoiceLine
from invoice_intake.validation.financial import validate_financials


def test_mixed_tax_calculation_uses_floor_per_tax_code():
    invoice = InvoiceExtraction(
        invoice_number="TF-2026-0115", currency="JPY",
        lines=[
            InvoiceLine(description="10 percent items", amount=39500, tax_code="T10"),
            InvoiceLine(description="8 percent items", amount=75840, tax_code="T08"),
        ], subtotal=115340, tax_amount=10017, total_amount=125357,
    )
    result = validate_financials(invoice)
    assert result.valid
    assert result.calculated_tax == 10017
    assert result.calculated_total == 125357


def test_detects_one_yen_total_mismatch():
    invoice = InvoiceExtraction(
        invoice_number="OSK-26-0128", currency="JPY",
        lines=[InvoiceLine(description="A", amount=134088, tax_code="T10")],
        subtotal=134088, tax_amount=13408, total_amount=147497,
    )
    result = validate_financials(invoice)
    assert not result.valid
    assert any(issue.code == "TOTAL_MISMATCH" for issue in result.issues)
    assert result.calculated_total == 147496
