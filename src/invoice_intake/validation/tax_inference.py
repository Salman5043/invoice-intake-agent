
import re
import unicodedata
from typing import Any

from invoice_intake.schemas import IngestedDocument, InvoiceExtraction


TAX_SUMMARY_PATTERN = re.compile(
    r"消費税\s*(8|10)\s*%\s*"
    r"\(\s*(?:対象|課税対象)\s*([\d,]+)\s*\)\s*"
    r"([\d,]+)"
)


def infer_tax_rates(
    invoice: InvoiceExtraction,
    document: IngestedDocument,
) -> tuple[InvoiceExtraction, dict[str, Any]]:
    """
    Infer missing line tax rates or reconcile a multi-rate tax summary.

    Tax corrections are allowed only when the source tax summaries,
    line-item tax groups, calculated tax, subtotal, and total reconcile.

    For scanned documents, AI-extracted field evidence is explicitly
    identified as the evidence source rather than independent OCR.
    """

    def skipped(reason: str) -> tuple[InvoiceExtraction, dict[str, Any]]:
        return invoice, {
            "applied": False,
            "reason": reason,
        }

    if not invoice.lines:
        return skipped("No line items were extracted.")

    source_text = "\n".join(
        page.text
        for page in document.pages
        if page.text
    )

    normalized_source = unicodedata.normalize("NFKC", source_text)
    matches = TAX_SUMMARY_PATTERN.findall(normalized_source)
    evidence_source = "document_text"

    if not matches:
        tax_evidence = (invoice.field_evidence or {}).get("tax_amount")

        if not tax_evidence:
            if not source_text.strip():
                return skipped(
                    "No source text is available and no tax summary "
                    "was found in extracted tax evidence."
                )

            return skipped(
                "No tax summary was found in document text or "
                "extracted tax evidence."
            )

        normalized_evidence = unicodedata.normalize(
            "NFKC",
            str(tax_evidence),
        )
        matches = TAX_SUMMARY_PATTERN.findall(normalized_evidence)
        evidence_source = "ai_extracted_field_evidence"

    if not matches:
        return skipped("No supported tax summary was identified.")

    # Parse all tax summaries and reject duplicate or unsupported rates.
    summaries: dict[int, dict[str, int]] = {}

    for rate_text, base_text, tax_text in matches:
        rate = int(rate_text)

        if rate in summaries:
            return skipped(
                f"Multiple tax summaries were found for the {rate}% rate."
            )

        summaries[rate] = {
            "taxable_base": int(base_text.replace(",", "")),
            "stated_tax": int(tax_text.replace(",", "")),
        }

    if invoice.subtotal is None:
        return skipped("Invoice subtotal is missing.")

    if invoice.tax_amount is None:
        return skipped("Invoice tax amount is missing.")

    if invoice.total_amount is None:
        return skipped("Invoice total amount is missing.")

    line_subtotal = sum(line.amount for line in invoice.lines)

    if invoice.subtotal != line_subtotal:
        return skipped(
            "Extracted invoice subtotal does not equal "
            "the sum of extracted line amounts."
        )

    # Multi-rate reconciliation: every line must already have a tax rate.
    if len(summaries) > 1:
        if any(
            line.tax_rate is None and line.tax_code is None
            for line in invoice.lines
        ):
            return skipped(
                "Multiple tax summaries cannot be reconciled "
                "unambiguously without an explicit tax assignment "
                "for every line item."
            )

        for line in invoice.lines:
            if line.tax_rate is None:
                return skipped(
                    "A line item has no normalized tax rate."
                )

            if line.tax_rate not in summaries:
                return skipped(
                    f"Line tax rate {line.tax_rate}% has no matching "
                    "tax summary."
                )

            expected_code = "T08" if line.tax_rate == 8 else "T10"

            if line.tax_code != expected_code:
                return skipped(
                    "A line tax code conflicts with its tax rate."
                )

        verified_tax_total = 0
        verified_summaries = []

        for rate, summary in summaries.items():
            taxable_base = sum(
                line.amount
                for line in invoice.lines
                if line.tax_rate == rate
            )

            if taxable_base != summary["taxable_base"]:
                return skipped(
                    f"The {rate}% tax summary taxable base does not "
                    "match the sum of line items assigned to that rate."
                )

            calculated_tax = (taxable_base * rate) // 100

            if calculated_tax != summary["stated_tax"]:
                return skipped(
                    f"The {rate}% tax summary does not match its "
                    "calculated tax amount."
                )

            verified_tax_total += calculated_tax
            verified_summaries.append({
                "rate": rate,
                "taxable_base": taxable_base,
                "verified_tax": calculated_tax,
            })

        expected_total = invoice.subtotal + verified_tax_total

        if invoice.total_amount != expected_total:
            return skipped(
                "Invoice total does not equal subtotal plus "
                "the verified multi-rate tax total."
            )

        original_tax_amount = invoice.tax_amount
        corrected = original_tax_amount != verified_tax_total

        updated_invoice = invoice

        if corrected:
            updated_invoice = invoice.model_copy(
                update={"tax_amount": verified_tax_total}
            )

        return updated_invoice, {
            "applied": corrected,
            "reconciliation_performed": True,
            "correction_type": "multi_rate_tax_reconciliation",
            "original_tax_amount": original_tax_amount,
            "corrected_tax_amount": verified_tax_total,
            "correction_made": corrected,
            "tax_summaries": verified_summaries,
            "evidence_source": evidence_source,
            "evidence": (
                "Each tax summary was reconciled against its matching "
                "line-item group. The verified tax total was reconciled "
                "against the invoice total."
            ),
        }

    # Single-rate inference: preserve existing assignments and only
    # fill missing tax information when the summary covers the subtotal.
    rate, summary = next(iter(summaries.items()))
    taxable_base = summary["taxable_base"]
    stated_tax = summary["stated_tax"]
    tax_code = "T08" if rate == 8 else "T10"

    missing_indexes = [
        index
        for index, line in enumerate(invoice.lines)
        if line.tax_rate is None and line.tax_code is None
    ]

    if not missing_indexes:
        return skipped("All line items already have tax information.")

    if taxable_base != invoice.subtotal:
        return skipped(
            "Taxable base does not equal the complete invoice subtotal."
        )

    if invoice.tax_amount != stated_tax:
        return skipped(
            "Tax summary amount does not match the extracted invoice tax."
        )

    calculated_tax = (taxable_base * rate) // 100

    if calculated_tax != stated_tax:
        return skipped(
            "Tax summary amount does not match the stated tax rate."
        )

    if invoice.total_amount != invoice.subtotal + calculated_tax:
        return skipped(
            "Invoice total does not equal subtotal plus verified tax."
        )

    for line in invoice.lines:
        if line.tax_rate is not None and line.tax_rate != rate:
            return skipped(
                "An existing line tax rate conflicts with the "
                "invoice-wide tax summary."
            )

        if line.tax_code is not None and line.tax_code != tax_code:
            return skipped(
                "An existing line tax code conflicts with the "
                "invoice-wide tax summary."
            )

    updated_lines = []

    for line in invoice.lines:
        if line.tax_rate is None and line.tax_code is None:
            updated_lines.append(
                line.model_copy(
                    update={
                        "tax_rate": rate,
                        "tax_code": tax_code,
                    }
                )
            )
        else:
            updated_lines.append(line)

    updated_invoice = invoice.model_copy(
        update={"lines": updated_lines}
    )

    return updated_invoice, {
        "applied": True,
        "rate": rate,
        "tax_code": tax_code,
        "taxable_base": taxable_base,
        "verified_tax_amount": stated_tax,
        "verified_line_count": len(updated_lines),
        "inferred_line_count": len(missing_indexes),
        "evidence_source": evidence_source,
        "evidence": (
            f"Verified {rate}% tax on the complete invoice subtotal "
            f"of {taxable_base:,}, tax amount {stated_tax:,}. "
            f"Filled {len(missing_indexes)} missing line tax assignment(s)."
        ),
    }
