
import pytest

from invoice_intake.extraction.groq_extractor import _normalize_header


def test_none_string_is_removed_from_notes():
    result = _normalize_header({"notes": ["None"]})

    assert result["notes"] == []


def test_null_and_empty_placeholders_are_removed():
    result = _normalize_header(
        {
            "notes": [
                "None",
                "null",
                "N/A",
                "  ",
                "not available",
                "なし",
                "記載なし",
            ]
        }
    )

    assert result["notes"] == []


def test_genuine_notes_are_preserved():
    genuine_note = (
        "Payment destination: Kasumigaseki Bank "
        "Marunouchi Branch, Ordinary Account 1234567"
    )

    result = _normalize_header(
        {"notes": [genuine_note]}
    )

    assert result["notes"] == [genuine_note]


def test_mixed_placeholder_and_genuine_notes():
    result = _normalize_header(
        {
            "notes": [
                "None",
                "Handwritten correction detected",
                "",
                "N/A",
            ]
        }
    )

    assert result["notes"] == [
        "Handwritten correction detected"
    ]


def test_string_note_is_normalized_to_list():
    result = _normalize_header(
        {"notes": "None"}
    )

    assert result["notes"] == []


def test_missing_notes_defaults_to_empty_list():
    result = _normalize_header({})

    assert result["notes"] == []


def test_supplier_and_customer_addresses_are_preserved_as_notes():
    result = _normalize_header(
        {
            "notes": [],
            "supplier_address": "Tokyo, Japan",
            "customer_name": "Sample Customer",
            "customer_address": "Osaka, Japan",
        }
    )

    assert result["notes"] == [
        "supplier_address: Tokyo, Japan",
        "customer_name: Sample Customer",
        "customer_address: Osaka, Japan",
    ]


def test_placeholder_address_is_not_added_as_note():
    result = _normalize_header(
        {
            "supplier_address": "None",
            "customer_address": "",
        }
    )

    assert result["notes"] == []


def test_invalid_notes_type_raises_error():
    with pytest.raises(
        ValueError,
        match="Header notes must be a list of strings",
    ):
        _normalize_header(
            {"notes": [123]}
        )
