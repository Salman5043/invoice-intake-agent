
import pytest

from invoice_intake.schemas import (
    DocumentPage,
    IngestedDocument,
    InvoiceExtraction,
    InvoiceLine,
)
from invoice_intake.validation.tax_inference import infer_tax_rates


def make_invoice(
    *,
    line_amounts: list[int] | None = None,
    subtotal: int = 1000,
    tax_amount: int = 100,
    total_amount: int = 1100,
    existing_tax_rate: int | None = None,
) -> InvoiceExtraction:
    amounts = line_amounts or [1000]

    lines = [
        InvoiceLine(
            description=f"Test item {index}",
            quantity=1,
            unit="個",
            unit_price=amount,
            amount=amount,
            tax_rate=existing_tax_rate,
            tax_code=(
                f"T{existing_tax_rate:02d}"
                if existing_tax_rate is not None
                else None
            ),
        )
        for index, amount in enumerate(amounts, start=1)
    ]

    return InvoiceExtraction(
        invoice_number="TEST-001",
        supplier_name="Test Supplier",
        currency="JPY",
        lines=lines,
        subtotal=subtotal,
        tax_amount=tax_amount,
        total_amount=total_amount,
    )


def make_document(text: str = "") -> IngestedDocument:
    return IngestedDocument(
        filename="test_invoice.pdf",
        file_type="pdf",
        pages=[
            DocumentPage(
                page_number=1,
                text=text,
                extraction_method="text_layer",
            )
        ],
        warnings=[],
    )


def test_infers_explicit_ten_percent_tax():
    invoice = make_invoice()
    document = make_document(
        "小計 1,000\n消費税 10%（対象 1,000） 100\n合計 1,100"
    )

    updated, result = infer_tax_rates(invoice, document)

    assert result["applied"] is True
    assert result["rate"] == 10
    assert result["tax_code"] == "T10"
    assert result["taxable_base"] == 1000
    assert result["verified_tax_amount"] == 100
    assert result["verified_line_count"] == 1

    assert updated.lines[0].tax_rate == 10
    assert updated.lines[0].tax_code == "T10"


def test_infers_explicit_eight_percent_tax():
    invoice = make_invoice(
        tax_amount=80,
        total_amount=1080,
    )
    document = make_document(
        "小計 1,000\n消費税 8%（対象 1,000） 80\n合計 1,080"
    )

    updated, result = infer_tax_rates(invoice, document)

    assert result["applied"] is True
    assert result["rate"] == 8
    assert result["tax_code"] == "T08"

    assert updated.lines[0].tax_rate == 8
    assert updated.lines[0].tax_code == "T08"


def test_does_not_infer_when_tax_summary_is_missing():
    invoice = make_invoice()
    document = make_document(
        "小計 1,000\n合計 1,100"
    )

    updated, result = infer_tax_rates(invoice, document)

    assert result["applied"] is False
    assert updated.lines[0].tax_rate is None
    assert updated.lines[0].tax_code is None


def test_does_not_infer_when_taxable_base_does_not_match():
    invoice = make_invoice()
    document = make_document(
        "消費税 10%（対象 900） 90"
    )

    updated, result = infer_tax_rates(invoice, document)

    assert result["applied"] is False
    assert "taxable base" in result["reason"].lower()
    assert updated.lines[0].tax_rate is None


def test_does_not_infer_when_tax_amount_does_not_match_invoice():
    invoice = make_invoice(tax_amount=99, total_amount=1099)
    document = make_document(
        "消費税 10%（対象 1,000） 100"
    )

    updated, result = infer_tax_rates(invoice, document)

    assert result["applied"] is False
    assert "tax summary amount" in result["reason"].lower()
    assert updated.lines[0].tax_rate is None


def test_does_not_infer_when_multiple_tax_summaries_are_present():
    invoice = make_invoice()
    document = make_document(
        "消費税 8%（対象 500） 40\n"
        "消費税 10%（対象 500） 50"
    )

    updated, result = infer_tax_rates(invoice, document)

    assert result["applied"] is False
    assert "unambiguous" in result["reason"].lower()
    assert updated.lines[0].tax_rate is None


def test_does_not_infer_when_source_text_is_unavailable():
    invoice = make_invoice()

    document = IngestedDocument(
        filename="scanned_invoice.jpg",
        file_type="jpg",
        pages=[
            DocumentPage(
                page_number=1,
                text="",
                image_path="data/rendered/scanned_invoice.jpg",
                extraction_method="image_file",
            )
        ],
        warnings=[],
    )

    updated, result = infer_tax_rates(invoice, document)

    assert result["applied"] is False
    assert "no source text" in result["reason"].lower()
    assert updated.lines[0].tax_rate is None


def test_does_not_overwrite_existing_line_tax_information():
    invoice = make_invoice(existing_tax_rate=10)
    document = make_document(
        "消費税 10%（対象 1,000） 100"
    )

    updated, result = infer_tax_rates(invoice, document)

    assert result["applied"] is False
    assert updated.lines[0].tax_rate == 10
    assert updated.lines[0].tax_code == "T10"


def test_does_not_infer_when_invoice_total_is_inconsistent():
    invoice = make_invoice(total_amount=1099)
    document = make_document(
        "消費税 10%（対象 1,000） 100"
    )

    updated, result = infer_tax_rates(invoice, document)

    assert result["applied"] is False
    assert "invoice total" in result["reason"].lower()
    assert updated.lines[0].tax_rate is None
