
from collections import defaultdict

from invoice_intake.schemas import (
    InvoiceExtraction,
    ValidationIssue,
    ValidationResult,
)


def validate_financials(invoice: InvoiceExtraction) -> ValidationResult:
    issues: list[ValidationIssue] = []

    if not invoice.lines:
        issues.append(
            ValidationIssue(
                code="NO_LINE_ITEMS",
                severity="error",
                message="No line items were extracted.",
                field="lines",
            )
        )

        return ValidationResult(
            valid=False,
            issues=issues,
        )

    calculated_subtotal = sum(
        line.amount for line in invoice.lines
    )

    taxable_by_code: dict[str, int] = defaultdict(int)

    for index, line in enumerate(invoice.lines, start=1):
        if line.tax_code is None:
            issues.append(
                ValidationIssue(
                    code="TAX_RATE_UNKNOWN",
                    severity="warning",
                    message=(
                        f"Tax rate is unknown for line {index}: "
                        f"{line.description}"
                    ),
                    field="lines",
                )
            )
        else:
            taxable_by_code[line.tax_code] += line.amount

        if (
            line.quantity is not None
            and line.unit_price is not None
            and line.quantity * line.unit_price != line.amount
        ):
            issues.append(
                ValidationIssue(
                    code="LINE_MATH_MISMATCH",
                    severity="warning",
                    message=(
                        f"Quantity × unit price does not equal "
                        f"amount on line {index}."
                    ),
                    field="lines",
                )
            )

    calculated_tax = 0

    for code, taxable_amount in taxable_by_code.items():
        rate = 8 if code == "T08" else 10

        calculated_tax += (
            taxable_amount * rate
        ) // 100

    calculated_total = (
        calculated_subtotal + calculated_tax
    )

    if (
        invoice.subtotal is not None
        and invoice.subtotal != calculated_subtotal
    ):
        issues.append(
            ValidationIssue(
                code="SUBTOTAL_MISMATCH",
                severity="error",
                message=(
                    f"Extracted subtotal {invoice.subtotal:,} "
                    f"does not equal line sum "
                    f"{calculated_subtotal:,}."
                ),
                field="subtotal",
            )
        )

    if (
        invoice.tax_amount is not None
        and invoice.tax_amount != calculated_tax
    ):
        issues.append(
            ValidationIssue(
                code="TAX_MISMATCH",
                severity="error",
                message=(
                    f"Extracted tax {invoice.tax_amount:,} "
                    f"does not equal calculated tax "
                    f"{calculated_tax:,}."
                ),
                field="tax_amount",
            )
        )

    if (
        invoice.total_amount is not None
        and invoice.total_amount != calculated_total
    ):
        issues.append(
            ValidationIssue(
                code="TOTAL_MISMATCH",
                severity="error",
                message=(
                    f"Extracted total {invoice.total_amount:,} "
                    f"does not equal calculated total "
                    f"{calculated_total:,}."
                ),
                field="total_amount",
            )
        )

    if invoice.currency != "JPY":
        issues.append(
            ValidationIssue(
                code="UNSUPPORTED_CURRENCY",
                severity="error",
                message=f"Unsupported currency: {invoice.currency}",
                field="currency",
            )
        )

    has_errors = any(
        issue.severity == "error"
        for issue in issues
    )

    return ValidationResult(
        valid=not has_errors,
        issues=issues,
        calculated_subtotal=calculated_subtotal,
        calculated_tax=calculated_tax,
        calculated_total=calculated_total,
    )
