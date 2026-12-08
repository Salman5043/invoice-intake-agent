# 1. Understanding the request

The goal is to automate invoice intake for Sample Trading Co., Ltd. The system should read invoices in different formats, extract structured invoice data, verify the extracted information, and register valid invoices in the existing accounting API.

The supplied dataset contains 12 invoices in PDF and image formats, including digital PDFs and scanned documents. The layouts vary between suppliers, and some documents may contain handwritten marks or imperfect image quality.

The most important business risks are:

- Incorrect invoice data entering the accounting system.
- Duplicate invoice registration and duplicate payments.
- Incorrect tax calculations or totals.
- Incorrect supplier identification.
- Missing information being silently guessed by an AI model.

I treated accuracy, traceability, and safe registration as more important than automatically processing every invoice without human involvement.

# 2. What you would have asked the client

Before deploying this system in a real business environment, I would clarify the following:

1. **Invoice formats:** Are there additional invoice formats, languages, or suppliers beyond the 12 supplied examples?
2. **Supplier identification:** Should supplier registration numbers take precedence over supplier names when the two do not match?
3. **Tax rules:** Are there additional tax rates, tax exemptions, rounding rules, or special tax treatments?
4. **Duplicate policy:** Should an invoice with the same supplier and invoice number always be rejected, or can authorized users override the duplicate check?
5. **Human approval:** Which employees are authorized to review and approve invoices?
6. **Corrections:** Should corrected invoice information be stored with an audit trail showing the original and revised values?
7. **Accounting integration:** Does the production accounting API support persistent storage, idempotency keys, and transaction-safe duplicate prevention?
8. **Volume and performance:** How many invoices are expected per day, and what processing time is acceptable?
9. **Data security:** Are there requirements for document retention, encryption, access control, and data residency?
10. **Operational requirements:** Should failed invoices be retried automatically, placed in a review queue, or escalated to an administrator?

These questions would help establish the production requirements without making unsupported assumptions.

# 3. Scoping decisions

The implementation focuses on a working end-to-end invoice intake pipeline within the assessment's limited development time.

**Implemented scope:**

- PDF and image document ingestion.
- Text extraction from digital PDFs.
- PDF page rendering and image-based extraction for scanned documents.
- Structured invoice header and line-item extraction using Groq.
- Pydantic validation of extracted data.
- Supplier matching against the accounting partner master.
- Supplier registration-number verification.
- Date validation.
- Financial validation of line amounts, subtotal, tax, and total.
- Tax-code inference when supported by invoice evidence.
- Duplicate checking against the accounting API and a local SQLite ledger.
- Human confirmation before accounting registration.
- Integration with the supplied accounting API.
- Automated tests for core extraction normalization, validation, and registration behavior.

**Scope intentionally limited:**

- A command-line interface is used instead of a web-based review dashboard.
- Processing is sequential rather than distributed.
- The implementation does not introduce a complex multi-agent architecture.
- Automatic correction of uncertain invoice values is avoided.
- Production authentication, role-based access control, and enterprise audit infrastructure are outside the assessment scope.

The system favors a safe review process over forcing uncertain documents into automatic registration.

# 4. Design and technology choices

The implementation uses Python and a modular architecture.

**Document ingestion**

PyMuPDF is used to inspect PDFs, extract their text layer, and render pages when image-based processing is required. Image documents are passed through the image extraction path.

**AI extraction**

Groq is used for invoice information extraction. A vision-capable model can process invoice images, while digital PDF text is supplied as text to avoid unnecessary image processing.

Extraction is separated into header extraction and line-item extraction. Larger line-item collections are split into smaller batches to control request size and reduce truncation.

**Structured data**

Pydantic models define the expected invoice structure, including:

- Invoice number and dates.
- Supplier name and registration number.
- Currency.
- Line-item descriptions, quantities, units, prices, amounts, and tax codes.
- Subtotal, tax, and total.
- Evidence and confidence information where available.

This prevents arbitrary model output from being treated as trusted application data.

**Deterministic validation**

Business rules are implemented in ordinary Python rather than delegated to the language model. These checks include supplier matching, date validation, duplicate detection, tax calculations, and financial reconciliation.

**Persistence**

SQLite is used for a local duplicate-registration ledger. The supplied accounting API remains the authoritative integration target for registration in this assessment.

**Accounting integration**

A dedicated accounting client communicates with the original `accounting_api.py` implementation over HTTP. It handles the API response envelope, authentication header, and error responses.

The supplied accounting API was preserved without changing its behavior.

# 5. How you used AI, and how you checked it

AI is used to interpret invoice content and extract structured information. It is not treated as the authority for financial correctness or registration decisions.

The extraction process is divided into two stages:

1. Extract invoice-level information, such as supplier, invoice number, dates, and totals.
2. Extract line items in batches, retaining evidence from the source document.

The resulting data is validated against Pydantic schemas before entering the business validation pipeline.

AI-generated values are checked through deterministic rules:

- Supplier name and registration number are compared with the accounting partner master.
- Dates are checked for validity and due-date consistency.
- Line-item amounts are reconciled against quantity and unit price where available.
- Line amounts are summed and compared with the invoice subtotal.
- Tax is recalculated using the applicable tax code and rounding rule.
- The calculated total is compared with the extracted invoice total.
- Duplicate checks are performed before registration.

Tax-code inference is applied only when the source document provides sufficient evidence to verify the tax rate, taxable base, and tax amount.

**Verification example: invoice_02.pdf**

The system extracted 26 line items from a two-page digital PDF.

| Field | Extracted and verified value |
|---|---:|
| Invoice number | OSK-26-0112 |
| Partner code | P-1004 |
| Subtotal | ¥1,419,080 |
| Tax rate | 10% |
| Tax amount | ¥141,908 |
| Total | ¥1,560,988 |
| Line items | 26 |

The tax amount was independently recalculated:

¥1,419,080 × 10% = ¥141,908

The line-item sum, subtotal, tax, and total reconciled successfully. The tax assignment was supported by the tax summary in the source document.

The invoice passed the validation pipeline with status `ready_for_review`.

The registration process then required explicit human confirmation before submission.

The project includes automated tests for validation and registration behavior. The complete test suite passed with 49 tests.

AI extraction is still probabilistic. Confidence values and valid JSON alone are not considered proof of correctness. Human review remains necessary for uncertain or high-risk cases.

# 6. Integrating with accounting system

The integration uses the supplied `accounting_api.py` implementation.

The application retrieves the partner master from the API and uses it to identify the correct partner code. It also retrieves existing invoices to perform duplicate checks before registration.

The API requires:

- A valid partner code.
- Invoice number.
- Issue and due dates.
- Currency.
- At least one line item.
- A non-empty description and unit for every line.
- Integer monetary amounts.
- Valid tax codes.
- Consistent subtotal, tax, and total amounts.

The application maps its validated invoice model into the API's expected request structure.

Registration requires explicit human approval. Invoices that fail hard validation checks are blocked. Invoices requiring review cannot be submitted without an explicit approval step.

**Integration verification**

Invoice `OSK-26-0112` was successfully registered through the original API.

The API returned accounting ID `ACC-0001`.

The record was independently retrieved using `GET /invoices`, and the health endpoint confirmed one registered invoice.

The supplied API was not modified.

**Integration limitations**

The supplied API stores registered invoices in memory. Its records are lost when the API server restarts.

Its duplicate check is not atomic under concurrent requests. Therefore, this implementation does not claim to provide concurrency-safe duplicate prevention. A production accounting integration should use persistent storage, database-level uniqueness constraints, and idempotent registration requests.

# 7. Cost, limits, and risk in production

The prototype uses Groq for AI extraction and local processing for document ingestion and deterministic validation.

The actual AI cost depends on the selected model, token consumption, image processing, invoice complexity, and provider pricing. A reliable production estimate requires representative invoice volumes and measured usage. Free-tier rate limits are not a production capacity guarantee.

**Main limitations and risks**

- **Model errors:** AI may misread supplier details, dates, amounts, or line items. Evidence-based validation and human review reduce this risk.
- **Image quality:** Low-resolution scans, handwriting, skewed pages, and unusual layouts can reduce extraction accuracy.
- **Large documents:** Large invoices require batching, which increases processing time and API requests.
- **Rate limits:** Free-tier API limits can interrupt processing. Production deployment needs an appropriate service plan, retry policies, and request monitoring.
- **Duplicate registration:** The supplied API's in-memory storage and non-atomic duplicate checks are not sufficient for concurrent production workloads.
- **Data protection:** Sending invoice content to an external AI provider requires an appropriate data-processing and privacy review.
- **Operational resilience:** Production deployment needs persistent job tracking, structured logs, monitoring, backups, and recovery procedures.
- **Human review:** Low-confidence or conflicting information should be reviewed rather than automatically registered.

**Production improvements**

For a production system, I would introduce persistent accounting integration, idempotency protection, a review dashboard, user authentication, audit logs, secure document storage, monitoring, and a controlled retry mechanism.

I would also benchmark extraction accuracy and processing cost across representative invoices before selecting a production model and capacity plan.

# 8. What you would do with another 8 hours

With another eight hours, I would prioritize the following:

1. Build a simple human-review interface showing the source document alongside extracted invoice fields and line items.
2. Add field-level correction and revalidation before registration.
3. Add confidence-based review rules and clearer handling of missing or uncertain fields.
4. Run and document a systematic evaluation across all 12 supplied invoices, recording extraction accuracy, financial validation results, and failure cases.
5. Improve handling of unusual invoice layouts, handwritten marks, and low-quality scans.
6. Add more integration tests for API errors, duplicate registration, and recovery scenarios.
7. Improve operational logging and document processing reports.
8. Finalize deployment instructions, production cost estimates based on measured usage, and a short demonstration of the complete workflow.