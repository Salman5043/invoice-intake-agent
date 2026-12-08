
from invoice_intake.schemas import InvoiceExtraction
from invoice_intake.validation.supplier import match_supplier


PARTNERS = [
    {
        "partner_code": "P-1002",
        "partner_name": "有限会社佐藤商店",
        "aliases": ["佐藤商店"],
        "registration_number": "T2020002000202",
    },
    {
        "partner_code": "P-1005",
        "partner_name": "みらいITソリューションズ株式会社",
        "aliases": ["みらいIT", "みらいITソリューションズ"],
        "registration_number": "T5050005000505",
    },
]


def test_supplier_name_and_registration_match():
    invoice = InvoiceExtraction(
        supplier_name="有限会社佐藤商店",
        supplier_registration_number="T2020002000202",
    )

    result = match_supplier(invoice, PARTNERS)

    assert result.matched is True
    assert result.partner_code == "P-1002"
    assert result.registration_number_matches is True
    assert result.issues == []


def test_alias_matches_but_registration_mismatch_is_flagged():
    invoice = InvoiceExtraction(
        supplier_name="佐藤商店",
        supplier_registration_number="T202002000202",
    )

    result = match_supplier(invoice, PARTNERS)

    assert result.matched is True
    assert result.partner_code == "P-1002"
    assert result.registration_number_matches is False
    assert [issue.code for issue in result.issues] == [
        "SUPPLIER_REGISTRATION_MISMATCH"
    ]


def test_unknown_supplier_does_not_match():
    invoice = InvoiceExtraction(
        supplier_name="未知の会社"
    )

    result = match_supplier(invoice, PARTNERS)

    assert result.matched is False
    assert result.issues[0].code == "SUPPLIER_NOT_FOUND"


def test_exact_registration_number_matches_despite_name_variation():
    invoice = InvoiceExtraction(
        supplier_name="みらいITソリューション株式会社",
        supplier_registration_number="T5050005000505",
    )

    result = match_supplier(invoice, PARTNERS)

    assert result.matched is True
    assert result.partner_code == "P-1005"
    assert result.partner_name == "みらいITソリューションズ株式会社"
    assert result.registration_number_matches is True
    assert [issue.code for issue in result.issues] == [
        "SUPPLIER_NAME_MISMATCH"
    ]


def test_registration_number_match_without_supplier_name():
    invoice = InvoiceExtraction(
        supplier_registration_number="T5050005000505",
    )

    result = match_supplier(invoice, PARTNERS)

    assert result.matched is True
    assert result.partner_code == "P-1005"
    assert result.registration_number_matches is True


def test_conflicting_name_and_registration_do_not_match():
    invoice = InvoiceExtraction(
        supplier_name="有限会社佐藤商店",
        supplier_registration_number="T5050005000505",
    )

    result = match_supplier(invoice, PARTNERS)

    assert result.matched is False
    assert result.partner_code is None
    assert result.issues[0].code == "SUPPLIER_IDENTITY_CONFLICT"


def test_duplicate_registration_number_is_ambiguous():
    duplicate_partners = [
        *PARTNERS,
        {
            "partner_code": "P-9999",
            "partner_name": "別の会社",
            "aliases": [],
            "registration_number": "T5050005000505",
        },
    ]

    invoice = InvoiceExtraction(
        supplier_name="みらいITソリューション株式会社",
        supplier_registration_number="T5050005000505",
    )

    result = match_supplier(invoice, duplicate_partners)

    assert result.matched is False
    assert result.issues[0].code == "SUPPLIER_MATCH_AMBIGUOUS"


def test_exact_registered_alias_does_not_create_name_mismatch_warning():
    partners = [
        {
            "partner_code": "P-1001",
            "partner_name": "株式会社山田製作所",
            "aliases": ["ヤマダ製作所", "山田製作所"],
            "registration_number": "T1010001000101",
        }
    ]

    invoice = InvoiceExtraction(
        invoice_number="YM-2026-0122",
        supplier_name="ヤマダ製作所",
        supplier_registration_number="T1010001000101",
        currency="JPY",
        lines=[],
    )

    result = match_supplier(invoice, partners)

    assert result.matched is True
    assert result.partner_code == "P-1001"
    assert result.registration_number_matches is True
    assert not any(
        issue.code == "SUPPLIER_NAME_MISMATCH"
        for issue in result.issues or []
    )

def test_original_accounting_api_partner_registration_no_is_recognized():
    partners = [
        {
            "partner_code": "P-1004",
            "name": "大阪機械工業株式会社",
            "aliases": ["大阪機械", "大阪機械工業"],
            "registration_no": "T4040004000404",
        }
    ]

    invoice = InvoiceExtraction(
        supplier_name="大阪機械工業株式会社",
        supplier_registration_number="T4040004000404",
    )

    result = match_supplier(invoice, partners)

    assert result.matched is True
    assert result.partner_code == "P-1004"
    assert result.registration_number_matches is True
    assert not any(
        issue.code == "PARTNER_REGISTRATION_NOT_CONFIGURED"
        for issue in result.issues or []
    )