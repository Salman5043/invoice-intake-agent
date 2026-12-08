
import base64
import json
import re
import time
from pathlib import Path
from typing import Any

import pymupdf
from groq import Groq, RateLimitError

from invoice_intake.config import get_settings
from invoice_intake.schemas import (
    DocumentPage,
    IngestedDocument,
    InvoiceExtraction,
    InvoiceLine,
)


# Keep individual output requests bounded.
HEADER_MAX_TOKENS = 1000
LINE_BATCH_MAX_TOKENS = 700

MAX_RATE_LIMIT_RETRIES = 4

# Group complete detected invoice rows into each request.
ROWS_PER_BATCH = 5

# Fallback limit for pages whose table structure cannot be detected.
MAX_TEXT_CHARS_PER_BATCH = 1600


INTEGER_PATTERN = re.compile(r"^[+-]?\d[\d,]*$")


HEADER_PROMPT = """
You extract invoice-level information from Japanese invoices.

Extract ONLY these invoice-level fields:
- invoice_number
- issue_date
- due_date
- supplier_name
- supplier_registration_number
- currency
- subtotal
- tax_amount
- total_amount
- notes
- field_evidence
- field_confidence

Do NOT extract line items. Return an empty lines array if the format
requires it.

The supplier is the issuer, not the recipient.

Use Gregorian ISO dates YYYY-MM-DD.
Convert Japanese era dates only when the date is legible.
All monetary values are integer JPY.
Never calculate or guess missing source values.

Currency must be JPY.

For each important field, provide a short verbatim evidence snippet
and a confidence score from 0 to 1.

If a field is unclear, return null and explain the uncertainty in notes.

Return one valid JSON object only.
"""


LINE_PROMPT = """
You extract line items from Japanese invoices.

The supplied content may contain complete table rows extracted from
PDF text blocks, or a segment of an invoice page.

Extract every distinct invoice line item in the supplied content.

For each line, return:
- description
- quantity
- unit
- unit_price
- amount
- tax_rate
- tax_code
- evidence
- confidence

Rules:
1. Preserve the original order of the rows.
2. Do not merge separate invoice rows.
3. Do not omit a row because some optional field is missing.
4. Do not invent missing values.
5. Discounts must be negative amounts when clearly shown as deductions.
6. Tax rate is 8 or 10 only when explicitly shown. Otherwise use null.
7. Map 8% to T08 and 10% to T10.
8. Amounts are integer JPY.
9. Do not extract invoice totals, subtotals, tax summaries, or page numbers
   as line items.
10. Keep evidence short and grounded in the supplied source.
11. If an expected line count is provided, return exactly that many
    distinct rows. Do not duplicate or silently omit rows.

Return one valid JSON object with a "lines" array.
Return JSON only.
"""


def _image_data_url(image_path: str) -> str:
    path = Path(image_path)

    suffix = path.suffix.lower()

    if suffix in {".jpg", ".jpeg"}:
        mime = "image/jpeg"
    elif suffix == ".webp":
        mime = "image/webp"
    else:
        mime = "image/png"

    encoded = base64.b64encode(
        path.read_bytes()
    ).decode("ascii")

    return f"data:{mime};base64,{encoded}"


def _remove_invisible_characters(value: str) -> str:
    for character in (
        "\u200b",
        "\u200c",
        "\u200d",
        "\ufeff",
        "\u2060",
    ):
        value = value.replace(character, "")

    return value


def _parse_json_response(raw: str | None) -> dict[str, Any]:
    if not raw or not raw.strip():
        raise ValueError("Groq returned an empty response.")

    cleaned = _remove_invisible_characters(raw.strip())

    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        first_newline = cleaned.find("\n")

        if first_newline >= 0:
            cleaned = cleaned[first_newline + 1:]

        if cleaned.rstrip().endswith("```"):
            cleaned = cleaned.rstrip()[:-3].strip()

    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Groq returned invalid JSON: {exc}"
        ) from exc

    if not isinstance(payload, dict):
        raise ValueError(
            "Groq response must be a JSON object."
        )

    return payload


def _request_json(
    client: Groq,
    model: str,
    system_prompt: str,
    user_content: list[dict[str, Any]],
    max_tokens: int,
) -> dict[str, Any]:

    for attempt in range(MAX_RATE_LIMIT_RETRIES + 1):
        try:
            response = client.chat.completions.create(
                model=model,
                messages=[
                    {
                        "role": "system",
                        "content": system_prompt,
                    },
                    {
                        "role": "user",
                        "content": user_content,
                    },
                ],
                temperature=0,
                max_completion_tokens=max_tokens,
                response_format={
                    "type": "json_object",
                },
            )

            choice = response.choices[0]

            if choice.finish_reason == "length":
                raise RuntimeError(
                    "Groq truncated its response because the output "
                    "token limit was reached. The result was rejected."
                )

            return _parse_json_response(
                choice.message.content
            )

        except RateLimitError as exc:
            if attempt >= MAX_RATE_LIMIT_RETRIES:
                raise

            delay = 30 * (attempt + 1)

            response_obj = getattr(exc, "response", None)

            if response_obj is not None:
                retry_after = response_obj.headers.get(
                    "retry-after"
                )

                if retry_after:
                    try:
                        delay = max(1, int(float(retry_after)))
                    except (TypeError, ValueError):
                        pass

            print(
                f"WARNING: Groq rate limit reached. "
                f"Retrying in {delay} seconds "
                f"(attempt {attempt + 1}/"
                f"{MAX_RATE_LIMIT_RETRIES})..."
            )

            time.sleep(delay)

    raise RuntimeError("Groq request failed unexpectedly.")


def _move_alias(
    data: dict[str, Any],
    alias: str,
    canonical: str,
) -> None:
    if alias not in data:
        return

    alias_value = data.pop(alias)

    if canonical in data:
        if data[canonical] != alias_value:
            raise ValueError(
                f"Conflicting values for '{canonical}' "
                f"and alias '{alias}'."
            )
        return

    data[canonical] = alias_value


def _normalize_tax_rate(value: Any) -> Any:
    if isinstance(value, str):
        normalized = (
            value.strip()
            .replace("%", "")
            .replace("％", "")
        )

        if normalized in {"8", "10"}:
            return int(normalized)

    return value


def _normalize_line_item(
    item: Any,
    index: int,
) -> InvoiceLine:
    if not isinstance(item, dict):
        raise ValueError(
            f"Line item {index} is not a JSON object."
        )

    line = dict(item)

    aliases = {
        "item_name": "description",
        "line_amount": "amount",
        "field_confidence": "confidence",
        "field_evidence": "evidence",
    }

    for alias, canonical in aliases.items():
        _move_alias(line, alias, canonical)

    if "tax_rate" in line:
        line["tax_rate"] = _normalize_tax_rate(
            line["tax_rate"]
        )

    return InvoiceLine.model_validate(line)



def _normalize_header(
    payload: dict[str, Any],
) -> dict[str, Any]:
    header = dict(payload)

    _move_alias(
        header,
        "invoice_date",
        "issue_date",
    )

    _move_alias(
        header,
        "supplier_tax_id",
        "supplier_registration_number",
    )

    def normalize_note(value: str) -> str | None:
        cleaned = value.strip()

        if not cleaned:
            return None

        placeholders = {
            "none",
            "null",
            "nil",
            "n/a",
            "na",
            "not available",
            "not applicable",
            "なし",
            "該当なし",
            "記載なし",
        }

        if cleaned.casefold() in placeholders:
            return None

        return cleaned

    notes = header.get("notes", [])

    if notes is None:
        notes = []
    elif isinstance(notes, str):
        notes = [notes]

    if not isinstance(notes, list) or not all(
        isinstance(note, str) for note in notes
    ):
        raise ValueError(
            "Header notes must be a list of strings."
        )

    normalized_notes = []

    for note in notes:
        cleaned = normalize_note(note)

        if cleaned is not None:
            normalized_notes.append(cleaned)

    header["notes"] = normalized_notes

    for field in (
        "supplier_address",
        "customer_name",
        "customer_address",
    ):
        value = header.pop(field, None)

        if value not in (None, ""):
            if not isinstance(value, str):
                value = str(value)

            cleaned = normalize_note(value)

            if cleaned is not None:
                header["notes"].append(
                    f"{field}: {cleaned}"
                )

    currency = header.get("currency")

    if isinstance(currency, str):
        if currency.strip() in {"¥", "￥", "円", "JPY"}:
            header["currency"] = "JPY"

    for field_name in (
        "field_evidence",
        "field_confidence",
    ):
        mapping = header.get(field_name)

        if mapping is None:
            mapping = {}

        if not isinstance(mapping, dict):
            raise ValueError(
                f"{field_name} must be a JSON object."
            )

        mapping = dict(mapping)

        _move_alias(
            mapping,
            "invoice_date",
            "issue_date",
        )

        _move_alias(
            mapping,
            "supplier_tax_id",
            "supplier_registration_number",
        )

        header[field_name] = mapping

    allowed_fields = {
        "invoice_number",
        "issue_date",
        "due_date",
        "supplier_name",
        "supplier_registration_number",
        "currency",
        "subtotal",
        "tax_amount",
        "total_amount",
        "notes",
        "field_evidence",
        "field_confidence",
    }

    return {
        key: value
        for key, value in header.items()
        if key in allowed_fields
    }


def _is_integer_field(value: str) -> bool:
    normalized = value.strip().replace(" ", "")
    return bool(INTEGER_PATTERN.fullmatch(normalized))


def _is_stacked_invoice_row(block_text: str) -> bool:
    """
    Recognize a five-field row stored as separate text lines:

        description
        quantity
        unit
        unit price
        amount

    This is deliberately conservative. A block is only treated as a
    structured row when all five fields can be identified.
    """

    lines = [
        _remove_invisible_characters(line).strip()
        for line in block_text.splitlines()
        if line.strip()
    ]

    if len(lines) != 5:
        return False

    description, quantity, unit, unit_price, amount = lines

    if not description or not unit:
        return False

    if _is_integer_field(description):
        return False

    if _is_integer_field(unit):
        return False

    if not _is_integer_field(quantity):
        return False

    if not _is_integer_field(unit_price):
        return False

    if not _is_integer_field(amount):
        return False

    return True



def _format_row_block(block_text: str) -> str:
    lines = [
        _remove_invisible_characters(line).strip()
        for line in block_text.splitlines()
        if line.strip()
    ]

    if len(lines) == 5:
        labels = (
            "Description",
            "Quantity",
            "Unit",
            "Unit price",
            "Amount",
        )
    elif len(lines) == 3:
        labels = (
            "Description",
            "Unit",
            "Amount",
        )
    else:
        raise ValueError(
            f"Unsupported invoice row format: {len(lines)} fields."
        )

    return "\n".join(
        f"{label}: {value}"
        for label, value in zip(labels, lines)
    )




def _parse_stacked_text_rows(page_text: str) -> list[str]:
    """
    Detect supported invoice rows from flattened PDF text.

    Five-field format:
        description
        quantity
        unit
        unit price
        amount

    Three-field format:
        description
        unit
        amount

    The three-field format supports charges such as packaging
    and transportation fees where quantity and unit price are absent.
    """

    lines = [
        _remove_invisible_characters(line).strip()
        for line in page_text.splitlines()
        if line.strip()
    ]

    # Restrict unit recognition to common invoice units.
    # This prevents labels such as 小計 and 消費税 from being
    # incorrectly interpreted as line-item units.
    valid_units = {
        "個",
        "式",
        "本",
        "枚",
        "台",
        "箱",
        "件",
        "組",
        "冊",
        "セット",
        "時間",
        "日",
        "月",
        "年",
        "kg",
        "g",
        "mg",
        "t",
        "m",
        "cm",
        "mm",
        "km",
        "m2",
        "m3",
        "L",
        "ml",
        "回",
        "人",
        "袋",
        "着",
        "足",
        "巻",
        "台",
    }

    rows: list[str] = []
    index = 0

    while index < len(lines):

        # First, try the five-field format.
        if index + 4 < len(lines):
            candidate = lines[index:index + 5]

            description, quantity, unit, unit_price, amount = candidate

            valid_five_field_row = (
                bool(description)
                and not _is_integer_field(description)
                and unit in valid_units
                and _is_integer_field(quantity)
                and _is_integer_field(unit_price)
                and _is_integer_field(amount)
            )

            if valid_five_field_row:
                rows.append(
                    _format_row_block("\n".join(candidate))
                )
                index += 5
                continue

        # If that failed, try the three-field format.
        if index + 2 < len(lines):
            candidate = lines[index:index + 3]

            description, unit, amount = candidate

            valid_three_field_row = (
                bool(description)
                and not _is_integer_field(description)
                and unit in valid_units
                and _is_integer_field(amount)
            )

            if valid_three_field_row:
                rows.append(
                    _format_row_block("\n".join(candidate))
                )
                index += 3
                continue

        index += 1

    return rows



def _get_pdf_page_blocks(
    document: IngestedDocument,
    page_number: int,
) -> list[str]:
    """
    Read the original PDF page and return its non-empty text blocks.

    DocumentPage.page_number is treated as one-based.
    """

    path = Path(document.file_path)

    if not path.exists():
        raise FileNotFoundError(
            f"Original PDF not found: {document.file_path}"
        )

    with pymupdf.open(path) as pdf:
        page_index = page_number - 1

        if page_index < 0 or page_index >= len(pdf):
            raise ValueError(
                f"Page number {page_number} is outside the PDF."
            )

        blocks = pdf[page_index].get_text("blocks")

    return [
        block[4].strip()
        for block in blocks
        if len(block) > 4 and block[4].strip()
    ]


def _group_rows_into_batches(
    rows: list[str],
) -> list[tuple[str, int]]:
    """
    Group complete rows without splitting a row across requests.

    Returns (batch_text, expected_row_count).
    """

    batches: list[tuple[str, int]] = []

    for start in range(0, len(rows), ROWS_PER_BATCH):
        group = rows[start:start + ROWS_PER_BATCH]

        batch_text = "\n\n".join(
            f"--- ROW {start + index + 1} ---\n{row}"
            for index, row in enumerate(group)
        )

        batches.append(
            (batch_text, len(group))
        )

    return batches


def _group_fallback_blocks(
    blocks: list[str],
) -> list[tuple[str, int | None]]:
    """
    Fallback for layouts where five-field rows cannot be identified.

    Keep complete PDF text blocks together. Do not split individual
    blocks or arbitrary lines.
    """

    batches: list[tuple[str, int | None]] = []
    current: list[str] = []
    current_chars = 0

    for block in blocks:
        block_length = len(block)

        if (
            current
            and current_chars + block_length
            > MAX_TEXT_CHARS_PER_BATCH
        ):
            batches.append(
                ("\n\n".join(current), None)
            )
            current = []
            current_chars = 0

        current.append(block)
        current_chars += block_length

    if current:
        batches.append(
            ("\n\n".join(current), None)
        )

    return batches


def _build_line_batches(
    document: IngestedDocument,
) -> list[tuple[int, str, str | None, int | None]]:
    """
    Return:
        (page_number, batch_text, image_path, expected_line_count)

    Text pages use supported three-field and five-field row detection.
    Image pages are processed one page at a time.
    """

    batches: list[
        tuple[int, str, str | None, int | None]
    ] = []

    for page in document.pages:

        if page.image_path and not page.text.strip():
            batches.append(
                (
                    page.page_number,
                    "",
                    page.image_path,
                    None,
                )
            )
            continue

        if not page.text.strip():
            continue

        structured_rows = _parse_stacked_text_rows(
            page.text
        )

        if structured_rows:
            page_batches = _group_rows_into_batches(
                structured_rows
            )

            print(
                f"INFO: Page {page.page_number}: detected "
                f"{len(structured_rows)} supported invoice row(s)."
            )

            for batch_text, expected_count in page_batches:
                batches.append(
                    (
                        page.page_number,
                        batch_text,
                        None,
                        expected_count,
                    )
                )

        else:
            print(
                f"INFO: Page {page.page_number}: no supported "
                "invoice row structure detected. "
                "Using complete-page text fallback."
            )

            batches.append(
                (
                    page.page_number,
                    page.text,
                    None,
                    None,
                )
            )

    return batches


def _build_header_content(
    document: IngestedDocument,
) -> list[dict[str, Any]]:
    content: list[dict[str, Any]] = [
        {
            "type": "text",
            "text": (
                f"Filename: {document.filename}\n"
                "Extract invoice-level information from all "
                "provided pages. Do not extract line items."
            ),
        }
    ]

    image_count = 0

    for page in document.pages:
        if page.text.strip():
            content.append(
                {
                    "type": "text",
                    "text": (
                        f"\n--- PAGE {page.page_number} ---\n"
                        f"{page.text}"
                    ),
                }
            )

        elif page.image_path:
            image_count += 1

            if image_count > 3:
                raise ValueError(
                    "This invoice contains more than 3 image pages. "
                    "Header extraction currently supports up to "
                    "3 image pages per invoice. No pages were omitted."
                )

            content.append(
                {
                    "type": "text",
                    "text": (
                        f"Invoice page {page.page_number}:"
                    ),
                }
            )

            content.append(
                {
                    "type": "image_url",
                    "image_url": {
                        "url": _image_data_url(
                            page.image_path
                        )
                    },
                }
            )

    return content


def _extract_header(
    client: Groq,
    model: str,
    document: IngestedDocument,
) -> dict[str, Any]:
    payload = _request_json(
        client=client,
        model=model,
        system_prompt=HEADER_PROMPT,
        user_content=_build_header_content(document),
        max_tokens=HEADER_MAX_TOKENS,
    )

    return _normalize_header(payload)


def _extract_line_batch(
    client: Groq,
    model: str,
    filename: str,
    page_number: int,
    batch_number: int,
    batch_text: str,
    image_path: str | None,
    expected_count: int | None,
) -> list[InvoiceLine]:

    instructions = (
        f"Filename: {filename}\n"
        f"Page: {page_number}\n"
        f"Line-item batch: {batch_number}\n"
        "Extract only the line items in this segment."
    )

    if expected_count is not None:
        instructions += (
            f"\nExpected line-item count: {expected_count}.\n"
            "Return exactly this many distinct rows. "
            "Do not omit or duplicate rows."
        )

    content: list[dict[str, Any]] = [
        {
            "type": "text",
            "text": instructions,
        }
    ]

    if image_path:
        content.append(
            {
                "type": "image_url",
                "image_url": {
                    "url": _image_data_url(image_path)
                },
            }
        )
    else:
        content.append(
            {
                "type": "text",
                "text": batch_text,
            }
        )

    payload = _request_json(
        client=client,
        model=model,
        system_prompt=LINE_PROMPT,
        user_content=content,
        max_tokens=LINE_BATCH_MAX_TOKENS,
    )

    raw_lines = payload.get(
        "lines",
        payload.get("line_items"),
    )

    if not isinstance(raw_lines, list):
        raise ValueError(
            f"Line-item batch {batch_number} on page "
            f"{page_number} did not return a lines array."
        )

    if (
        expected_count is not None
        and len(raw_lines) != expected_count
    ):
        raise ValueError(
            f"Line-item count mismatch on page {page_number}, "
            f"batch {batch_number}: expected {expected_count}, "
            f"received {len(raw_lines)}. "
            "The batch was rejected to avoid silent data loss."
        )

    return [
        _normalize_line_item(item, index)
        for index, item in enumerate(raw_lines, start=1)
    ]


def extract_invoice(
    document: IngestedDocument,
) -> InvoiceExtraction:
    settings = get_settings()

    if not settings.groq_api_key:
        raise RuntimeError(
            "GROQ_API_KEY is missing. "
            "Add it to your local .env file."
        )

    if not document.pages:
        raise ValueError(
            "The document contains no pages."
        )

    client = Groq(
        api_key=settings.groq_api_key
    )

    print(
        "INFO: Extracting invoice header and totals..."
    )

    header = _extract_header(
        client=client,
        model=settings.groq_model,
        document=document,
    )

    batches = _build_line_batches(document)

    if not batches:
        raise ValueError(
            "No readable text or image pages were available "
            "for line-item extraction."
        )

    extracted_lines: list[InvoiceLine] = []

    expected_total: int | None = 0
    has_unknown_count = False

    for _, _, _, expected_count in batches:
        if expected_count is None:
            has_unknown_count = True
        else:
            expected_total += expected_count

    print(
        f"INFO: Extracting line items in {len(batches)} batch(es)..."
    )

    if not has_unknown_count:
        print(
            f"INFO: Detected {expected_total} expected line item(s) "
            "across the document."
        )

    for batch_number, (
        page_number,
        batch_text,
        image_path,
        expected_count,
    ) in enumerate(batches, start=1):

        expected_label = (
            f", expected {expected_count} row(s)"
            if expected_count is not None
            else ""
        )

        print(
            f"INFO: Processing line batch {batch_number}/"
            f"{len(batches)} (page {page_number}"
            f"{expected_label})..."
        )

        batch_lines = _extract_line_batch(
            client=client,
            model=settings.groq_model,
            filename=document.filename,
            page_number=page_number,
            batch_number=batch_number,
            batch_text=batch_text,
            image_path=image_path,
            expected_count=expected_count,
        )

        extracted_lines.extend(batch_lines)

        print(
            f"INFO: Batch {batch_number} returned "
            f"{len(batch_lines)} line item(s)."
        )

    if not extracted_lines:
        raise ValueError(
            "No line items were extracted. "
            "The invoice was not accepted."
        )

    if not has_unknown_count and len(extracted_lines) != expected_total:
        raise ValueError(
            f"Document line-item count mismatch: "
            f"expected {expected_total}, "
            f"received {len(extracted_lines)}."
        )

    final_payload = {
        **header,
        "lines": [
            line.model_dump(mode="json")
            for line in extracted_lines
        ],
    }

    invoice = InvoiceExtraction.model_validate(
        final_payload
    )

    print(
        "INFO: Extraction completed. "
        f"{len(invoice.lines)} line item(s) were combined "
        "and passed Pydantic validation."
    )

    return invoice
