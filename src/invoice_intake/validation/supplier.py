
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Iterable

from invoice_intake.schemas import InvoiceExtraction, ValidationIssue


def normalize_name(value: str | None) -> str:
    if not value:
        return ""

    value = unicodedata.normalize("NFKC", value)

    return re.sub(
        r"[\s　・,，.．株式会社有限会社()（）「」『』]",
        "",
        value,
    ).casefold()


def normalize_registration(value: str | None) -> str:
    if not value:
        return ""

    return unicodedata.normalize("NFKC", value).strip().upper()


def _first(record: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if record.get(key) not in (None, ""):
            return record[key]

    return None


def _partner_names(partner: dict[str, Any]) -> tuple[str, list[str]]:
    official_name = str(
        _first(
            partner,
            "partner_name",
            "name",
            "supplier_name",
            "company_name",
        ) or ""
    )

    aliases = _first(partner, "aliases", "alias_names") or []

    if isinstance(aliases, str):
        aliases = [aliases]

    return official_name, [str(alias) for alias in aliases]



def _partner_registration(partner: dict[str, Any]) -> str:
    return normalize_registration(
        _first(
            partner,
            "registration_no",
            "registration_number",
            "supplier_registration_number",
            "invoice_registration_number",
            "qualified_invoice_issuer_number",
        )
    )



def _partner_code(partner: dict[str, Any]) -> Any:
    return _first(
        partner,
        "partner_code",
        "code",
        "id",
    )


def _name_matches_partner(
    extracted_name: str,
    partner: dict[str, Any],
) -> bool:
    if not extracted_name:
        return False

    official_name, aliases = _partner_names(partner)

    return any(
        extracted_name == normalize_name(name)
        for name in [official_name, *aliases]
    )


@dataclass
class SupplierMatch:
    matched: bool
    partner_code: str | None = None
    partner_name: str | None = None
    registration_number_matches: bool | None = None
    issues: list[ValidationIssue] | None = None


def match_supplier(
    invoice: InvoiceExtraction,
    partners: Iterable[dict[str, Any]],
) -> SupplierMatch:
    issues: list[ValidationIssue] = []
    partner_records = list(partners)

    extracted_name = normalize_name(invoice.supplier_name)
    extracted_registration = normalize_registration(
        invoice.supplier_registration_number
    )

    name_candidates: list[tuple[dict[str, Any], str]] = []
    registration_candidates: list[tuple[dict[str, Any], str]] = []

    for partner in partner_records:
        official_name, _ = _partner_names(partner)

        if _name_matches_partner(extracted_name, partner):
            name_candidates.append((partner, official_name))

        master_registration = _partner_registration(partner)

        if (
            extracted_registration
            and master_registration
            and extracted_registration == master_registration
        ):
            registration_candidates.append((partner, official_name))

    if not extracted_name and not extracted_registration:
        issues.append(
            ValidationIssue(
                code="SUPPLIER_NAME_MISSING",
                severity="error",
                message=(
                    "Supplier name and registration number "
                    "were not extracted."
                ),
                field="supplier_name",
            )
        )
        return SupplierMatch(False, issues=issues)

    if len(registration_candidates) > 1:
        issues.append(
            ValidationIssue(
                code="SUPPLIER_MATCH_AMBIGUOUS",
                severity="error",
                message=(
                    "Registration number matched more than "
                    "one accounting partner."
                ),
                field="supplier_registration_number",
            )
        )
        return SupplierMatch(False, issues=issues)

    if len(name_candidates) > 1:
        issues.append(
            ValidationIssue(
                code="SUPPLIER_MATCH_AMBIGUOUS",
                severity="error",
                message=(
                    "Supplier name matched more than one "
                    "accounting partner."
                ),
                field="supplier_name",
            )
        )
        return SupplierMatch(False, issues=issues)

    selected_partner: dict[str, Any] | None = None
    official_name = ""

    if registration_candidates:
        selected_partner, official_name = registration_candidates[0]

        if name_candidates:
            name_partner = name_candidates[0][0]

            registration_code = _partner_code(selected_partner)
            name_code = _partner_code(name_partner)

            if (
                registration_code is not None
                and name_code is not None
                and str(registration_code) != str(name_code)
            ):
                issues.append(
                    ValidationIssue(
                        code="SUPPLIER_IDENTITY_CONFLICT",
                        severity="error",
                        message=(
                            "Supplier name and registration number "
                            "identify different accounting partners."
                        ),
                        field="supplier_name",
                    )
                )
                return SupplierMatch(False, issues=issues)

        # An exact official-name OR registered-alias match is valid.
        # Only warn when the extracted name matches neither.
        if (
            extracted_name
            and not _name_matches_partner(
                extracted_name,
                selected_partner,
            )
        ):
            issues.append(
                ValidationIssue(
                    code="SUPPLIER_NAME_MISMATCH",
                    severity="warning",
                    message=(
                        f"Extracted supplier name "
                        f"'{invoice.supplier_name}' differs from "
                        f"the official partner name "
                        f"'{official_name}' and its registered aliases. "
                        "Registration number matches the partner master; "
                        "verify the name discrepancy manually."
                    ),
                    field="supplier_name",
                )
            )

    elif name_candidates:
        selected_partner, official_name = name_candidates[0]

    else:
        issues.append(
            ValidationIssue(
                code="SUPPLIER_NOT_FOUND",
                severity="error",
                message=(
                    f"Supplier '{invoice.supplier_name}' did not match "
                    "any accounting partner or alias, and no exact "
                    "registration-number match was found."
                ),
                field="supplier_name",
            )
        )
        return SupplierMatch(False, issues=issues)

    partner_code = _partner_code(selected_partner)
    master_registration = _partner_registration(selected_partner)

    registration_matches: bool | None = None

    if master_registration and extracted_registration:
        registration_matches = (
            master_registration == extracted_registration
        )

        if not registration_matches:
            issues.append(
                ValidationIssue(
                    code="SUPPLIER_REGISTRATION_MISMATCH",
                    severity="warning",
                    message=(
                        f"Extracted registration number "
                        f"'{invoice.supplier_registration_number}' "
                        f"does not match partner master "
                        f"'{master_registration}'. Manual verification "
                        "is required."
                    ),
                    field="supplier_registration_number",
                )
            )

    elif master_registration and not extracted_registration:
        issues.append(
            ValidationIssue(
                code="SUPPLIER_REGISTRATION_MISSING",
                severity="warning",
                message=(
                    "Partner master has a registration number, "
                    "but none was extracted from the invoice."
                ),
                field="supplier_registration_number",
            )
        )

    elif not master_registration:
        issues.append(
            ValidationIssue(
                code="PARTNER_REGISTRATION_NOT_CONFIGURED",
                severity="warning",
                message=(
                    "The matched partner has no registration number "
                    "in the accounting master; verify manually."
                ),
                field="supplier_registration_number",
            )
        )

    return SupplierMatch(
        matched=True,
        partner_code=(
            str(partner_code)
            if partner_code is not None
            else None
        ),
        partner_name=official_name,
        registration_number_matches=registration_matches,
        issues=issues,
    )
