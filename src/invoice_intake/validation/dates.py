from invoice_intake.schemas import InvoiceExtraction, ValidationIssue


def validate_dates(invoice: InvoiceExtraction) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    if invoice.issue_date is None:
        issues.append(ValidationIssue(code="ISSUE_DATE_MISSING", severity="error", message="Invoice issue date is missing or could not be parsed.", field="issue_date"))
    if invoice.due_date is None:
        issues.append(ValidationIssue(code="DUE_DATE_MISSING", severity="error", message="Invoice due date is missing or could not be parsed; the accounting API requires it.", field="due_date"))
    if invoice.issue_date and invoice.due_date and invoice.due_date < invoice.issue_date:
        issues.append(ValidationIssue(code="DUE_DATE_BEFORE_ISSUE_DATE", severity="error", message="Due date is earlier than issue date.", field="due_date"))
    return issues
