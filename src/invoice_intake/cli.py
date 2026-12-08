
import argparse
import json
from pathlib import Path
from typing import Any

from invoice_intake.accounting.client import AccountingAPIError, AccountingClient
from invoice_intake.accounting.registration import (
    RegistrationNotAllowed,
    register_validated_invoice,
)
from invoice_intake.config import get_settings
from invoice_intake.extraction.groq_extractor import extract_invoice
from invoice_intake.ingestion.document_loader import ingest_document
from invoice_intake.schemas import ValidationIssue
from invoice_intake.validation.financial import validate_financials
from invoice_intake.validation.pipeline import ValidationDecision, validate_invoice
from invoice_intake.validation.tax_inference import infer_tax_rates


def _print_result(result: dict[str, Any]) -> None:
    print(json.dumps(result, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract, validate, and optionally register a Japanese invoice"
    )
    parser.add_argument(
        "invoice",
        type=Path,
        help="Path to a PDF or image invoice",
    )
    parser.add_argument(
        "--extract",
        action="store_true",
        help="Call the configured Groq model",
    )
    parser.add_argument(
        "--validate",
        action="store_true",
        help="Run supplier/date/duplicate checks against the accounting API (also extracts)",
    )
    parser.add_argument(
        "--register",
        action="store_true",
        help="Attempt accounting registration after full validation; also extracts and validates",
    )
    parser.add_argument(
        "--approve-review",
        action="store_true",
        help="Acknowledge non-blocking validation warnings before interactive registration approval",
    )

    args = parser.parse_args()

    if args.approve_review and not args.register:
        parser.error("--approve-review can only be used together with --register")

    if not args.invoice.is_file():
        parser.error(f"Invoice file does not exist: {args.invoice}")

    document = ingest_document(args.invoice)

    print(f"File: {document.filename}")
    print(f"Pages: {len(document.pages)}")

    for page in document.pages:
        print(
            f"  Page {page.page_number}: {page.extraction_method}; "
            f"text chars={len(page.text)}; image={page.image_path}"
        )

    for warning in document.warnings:
        print(f"WARNING: {warning}")

    if not (args.extract or args.validate or args.register):
        return

    invoice = extract_invoice(document)

    # Apply only deterministic, source-supported tax inference.
    invoice, tax_inference = infer_tax_rates(invoice, document)

    financial = validate_financials(invoice)

    result: dict[str, Any] = {
        "invoice": invoice.model_dump(mode="json"),
        "tax_inference": tax_inference,
        "financial_validation": financial.model_dump(),
    }

    if args.validate or args.register:
        settings = get_settings()

        try:
            accounting = AccountingClient()
            partners = accounting.get_partners()
            existing_invoices = accounting.get_invoices()

            decision = validate_invoice(
                invoice,
                partners,
                existing_invoices,
                settings.database_path,
            )

        except AccountingAPIError as exc:
            accounting = None

            decision = ValidationDecision(
                status="blocked",
                financial_valid=financial.valid,
                issues=[
                    ValidationIssue(
                        code="ACCOUNTING_API_UNAVAILABLE",
                        severity="error",
                        message=str(exc),
                    )
                ],
            )

        result["overall_validation"] = decision.model_dump()

        if args.register:
            if accounting is None:
                result["registration"] = {
                    "status": "not_registered",
                    "reason": "Accounting API is unavailable.",
                }

            elif decision.status == "blocked":
                result["registration"] = {
                    "status": "not_registered",
                    "reason": (
                        "Validation status is blocked; "
                        "resolve the errors before registration."
                    ),
                }

            elif (
                decision.status == "needs_review"
                and not args.approve_review
            ):
                result["registration"] = {
                    "status": "not_registered",
                    "reason": (
                        "Validation warnings require manual review. "
                        "Re-run with --approve-review only after "
                        "reviewing and accepting the warnings."
                    ),
                }

            else:
                try:
                    confirmation = input(
                        f"Type REGISTER to submit invoice "
                        f"{invoice.invoice_number} "
                        f"for partner {decision.partner_code}: "
                    ).strip()

                    if confirmation != "REGISTER":
                        result["registration"] = {
                            "status": "not_registered",
                            "reason": (
                                "Human confirmation was not provided."
                            ),
                        }
                    else:
                        registered = register_validated_invoice(
                            invoice,
                            decision,
                            accounting,
                            settings.database_path,
                            approved_by_human=True,
                        )

                        result["registration"] = {
                            "status": "registered",
                            "accounting_invoice": registered,
                        }

                except (
                    RegistrationNotAllowed,
                    AccountingAPIError,
                ) as exc:
                    result["registration"] = {
                        "status": "not_registered",
                        "reason": str(exc),
                        "http_status": getattr(
                            exc,
                            "status_code",
                            None,
                        ),
                    }

    # Print the complete result once, after registration handling.
    _print_result(result)


if __name__ == "__main__":
    main()
