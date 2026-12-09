# Japanese Invoice Intake Agent

A Python prototype for extracting Japanese invoices using Groq, validating extracted data, and registering human-approved invoices through the accounting API supplied with the assessment.

The project processes digital PDFs, scanned PDFs, and image-based invoices. It combines AI-powered extraction with deterministic validation to reduce incorrect invoice entries and duplicate registrations.

## Current implementation

- Digital PDF text extraction using PyMuPDF.
- Scanned PDF rendering and image-based document processing.
- Groq text and vision extraction with structured Pydantic models.
- Batched line-item extraction for invoices with many rows.
- Evidence fields and extraction confidence information.
- Deterministic financial checks, including line sums, tax calculations, and per-tax-code floor rounding.
- Supplier matching against the accounting partner master, including registration-number verification.
- Invoice date and due-date validation.
- Duplicate checks against the accounting API and a local SQLite registration ledger.
- Tax-code inference only when supported by source-document evidence.
- Explicit human confirmation before accounting registration.
- Blocking of invoices with hard validation failures.
- Local duplicate ledger updates only after a successful accounting API response.
- A launcher that starts or reuses the assessment-provided accounting API when validation or registration is requested.

## Requirements

- Python 3.11 or later.
- [uv](https://docs.astral.sh/uv/) for dependency and environment management.
- A Groq API key.
- The assessment-provided `accounting_api.py` file.

## Setup (Windows PowerShell)

Clone or extract the project and navigate to its root directory:

```powershell
cd D:\invoice-intake-agent
```

Install dependencies:

```powershell
uv sync
```

Create your local environment file:

```powershell
Copy-Item .env.example .env
```

Add your Groq API key to `.env`:

```dotenv
GROQ_API_KEY=your_groq_api_key
```

Configure the model and other settings as required by `.env.example`.

Keep `.env` private. Do not commit API keys or other secrets.

Groq Free-tier rate limits vary by model and account. Check the Groq console for the limits applicable to your account.

## Run the application

The recommended entry point is `run.py`. It provides a single-command workflow for invoice processing and accounting API integration.

### Extract an invoice

```powershell
uv run python run.py invoices/invoice_01.pdf --extract
```

Extraction-only execution does not start the accounting API.

### Validate an invoice

```powershell
uv run python run.py invoices/invoice_01.pdf --validate
```

The launcher starts the assessment-provided accounting API if it is not already running, waits for it to become healthy, and then runs invoice extraction and validation.

### Register an invoice

```powershell
uv run python run.py invoices/invoice_01.pdf --register
```

The application extracts and validates the invoice, displays the results, and requests explicit human confirmation before registration.

When the launcher starts the accounting API, it keeps that API running after the CLI finishes so that registered records can be inspected. Press `Ctrl+C` to stop the API and exit the launcher.

If the accounting API is already running, the launcher reuses it and does not stop that existing process.

The launcher also supports:

```powershell
uv run python run.py --help
```

## Accounting API

The assessment supplies the original `accounting_api.py` implementation. This project integrates with that API without changing its behavior.

The API listens on:

```text
http://localhost:8080
```

### Health check

```powershell
Invoke-RestMethod -Uri "http://localhost:8080/health"
```

### API configuration

The supplied API uses:

- Base URL: `http://localhost:8080`
- API key: `demo-key-1234`
- Authentication header: `X-API-Key`
- Five predefined partner records.
- Tax codes `T10` and `T08`.

The API stores invoice records in memory. All registered records are cleared when the API process stops or restarts. This is a limitation of the supplied assessment API, not a durable production accounting database.

The supplied API's duplicate check is sequential and is not atomic under concurrent requests. A production system should enforce uniqueness at the database level and support idempotent registration.

### Running the API separately

For manual testing, the API can also be started in a separate terminal:

```powershell
uv run python accounting_api.py
```

When using this approach, the CLI can be run directly:

```powershell
uv run python -m invoice_intake.cli invoices/invoice_01.pdf --validate
```

## Inspect or extract an invoice

Run the CLI without additional operation flags to inspect the document and its ingestion information:

```powershell
uv run python -m invoice_intake.cli invoices/invoice_02.pdf
```

Extract structured invoice information:

```powershell
uv run python -m invoice_intake.cli invoices/invoice_01.pdf --extract
```

The extraction pipeline identifies the document type, extracts available text or prepares image content, and uses Groq to produce structured invoice data.

For invoices with multiple pages or many line items, extraction is performed in batches.

## Validate an invoice

Validate an invoice against the accounting partner master and existing invoice records:

```powershell
uv run python run.py invoices/invoice_04.jpg --validate
```

The validation pipeline checks:

- Supplier identity and registration number.
- Invoice and due dates.
- Duplicate invoice records.
- Line-item calculations.
- Subtotal, tax, and total reconciliation.
- Currency and required accounting fields.

### Validation statuses

| Status | Meaning |
|---|---|
| `ready_for_review` | Deterministic validation passed. Human authorization is still required before registration. |
| `needs_review` | Non-blocking warnings require human inspection and explicit approval. |
| `blocked` | A hard validation failure, duplicate, or unavailable accounting API prevents registration. |

A successful extraction does not automatically mean that an invoice is safe to register. Extracted values must be checked against the source document and validation results.

## Register an invoice

First validate the invoice and inspect the extracted fields, financial calculations, supplier match, and warnings.

For an invoice with no validation issues:

```powershell
uv run python run.py invoices/invoice_02.pdf --register
```

The CLI performs extraction and validation, displays the results, and requests explicit confirmation.

To authorize registration, type:

```text
REGISTER
```

The invoice is submitted only after this confirmation.

### Invoices requiring review

For an invoice with non-blocking warnings, inspect the original document and determine whether the warnings are acceptable before proceeding.

Use:

```powershell
uv run python run.py invoices/invoice_04.jpg --register --approve-review
```

The `--approve-review` flag acknowledges the non-blocking warnings as a group. It does not individually resolve warnings or bypass hard validation failures.

The CLI still requires the operator to type `REGISTER`.

Invoices with `blocked` status cannot be registered. Missing tax codes and required accounting fields also prevent payload creation. In particular, the original accounting API requires a non-empty unit for every line item; the application does not invent missing units.

### Registration behavior

The registration process:

1. Builds the accounting API payload from validated invoice data.
2. Submits the invoice to the supplied accounting API.
3. Receives the accounting response.
4. Records the successful registration in the local SQLite duplicate ledger.

The local ledger is updated only after a successful API response. If the API request fails, the local ledger is not updated.

The accounting API and local ledger provide duplicate checks, but the supplied API's in-memory storage and non-atomic duplicate check do not provide production-grade concurrency protection.

## Verified integration example

The following invoice was successfully extracted, validated, approved, and registered using the original assessment API.

| Field | Verified result |
|---|---:|
| Invoice number | `OSK-26-0112` |
| Partner code | `P-1004` |
| Supplier | 大阪機械工業株式会社 |
| Line items | 26 |
| Subtotal | ¥1,419,080 |
| Tax rate | 10% |
| Tax amount | ¥141,908 |
| Total | ¥1,560,988 |
| Accounting ID | `ACC-0001` |
| Registration status | `registered` |

The registration was independently verified by retrieving the record through `GET /invoices`. The API health endpoint also reported one registered invoice at the time of verification.

The supplied API stores records in memory, so this record is not expected to survive an API restart.

## Tests

Run the complete automated test suite:

```powershell
uv run pytest -q
```

The latest verified test result is:

```text
56 passed in 1.86s
```

The tests cover supplier matching, registration-number verification, financial validation, date checks, duplicate detection, extraction normalization, ingestion, accounting registration behavior, and launcher behavior.

## Configuration

The application reads configuration from `.env` and/or environment variables.

| Variable | Purpose |
|---|---|
| `GROQ_API_KEY` | Groq API authentication |
| `GROQ_MODEL` | Groq model selection |
| `ACCOUNTING_API_BASE_URL` | Accounting API base URL |
| `ACCOUNTING_API_KEY` | Accounting API authentication |
| `DATABASE_PATH` | Local SQLite database path |

The default accounting API configuration targets the assessment-provided local API.

Refer to `.env.example` for the project's default configuration.

## Scope and limitations

This is an assessment prototype, not a production accounting deployment.

- The accounting API supplied with the assessment stores records in memory and clears them when restarted.
- The supplied API's duplicate check is not atomic under concurrent requests.
- The local SQLite ledger is not a replacement for durable accounting-system storage.
- The prototype uses a CLI for review and approval; a dedicated correction UI is future work.
- A durable production audit workflow and role-based approval controls are not implemented.
- Tax-inclusive invoice interpretation is not inferred automatically. Ambiguous cases require human review.
- AI confidence scores are estimates, not calibrated probabilities.
- Poor image quality, handwriting, and unusual invoice layouts may affect extraction accuracy.
- Groq Free-tier limits can restrict processing throughput and may cause long retry delays.
- Production use requires appropriate data protection, monitoring, persistent storage, and operational controls.

## Future improvements

With additional development time, the next priorities would be:

1. A human-review dashboard showing the original invoice alongside extracted fields.
2. Field-level correction and revalidation.
3. Confidence-based review rules.
4. Evaluation metrics across all 12 supplied invoices.
5. More robust handling of unusual layouts and low-quality scans.
6. Persistent integration with an actual accounting system.
7. Database-level duplicate constraints and idempotent registration.
8. Structured logging, monitoring, and production deployment controls.