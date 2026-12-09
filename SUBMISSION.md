# 1. Understanding the request

The goal is to automate invoice intake for Sample Trading Co., Ltd. The system should read invoices in different formats, extract structured invoice data, verify the extracted information, and register valid invoices in the existing accounting API.

The supplied dataset contains 12 invoices in PDF and image formats, including digital PDFs and scanned documents. The layouts vary between suppliers, and some documents contain handwritten marks or imperfect image quality.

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
- Automated tests for extraction normalization, validation, and registration behavior.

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

PyMuPDF is used to inspect PDFs, extract their text layer, and render pages when image-based processing is required. Image documents are processed through the image extraction path.

**AI extraction**

Groq is used for invoice information extraction, with the configurable vision-capable model `qwen/qwen3.8-27b`.

Digital PDF text is supplied directly to the model to avoid unnecessary image processing. Scanned images and rendered scanned PDF pages use image-based extraction.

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

SQLite is used for a local duplicate-registration ledger. The supplied accounting API remains the integration target for accounting registration.

**Accounting integration**

A dedicated accounting client communicates with the original `accounting_api.py` implementation over HTTP. It handles the API response envelope, authentication header, and error responses.

The assessment-provided accounting API was preserved without changing its behavior.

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

The invoice passed the validation pipeline with status `ready_for_review`. Registration then required explicit human confirmation.

**Evaluation across the supplied invoices**

All 12 sample invoices produced structured extraction results that passed Pydantic validation. Financial validation passed for 11 of the 12 invoices.

Important findings included:

- **Invoice 04:** The extracted supplier registration number did not match the accounting partner master. It requires human verification.
- **Invoice 06:** Currency was inferred as JPY from the Japanese invoice context rather than an explicit currency symbol. This should be reviewed.
- **Invoice 07:** It is a duplicate candidate of Invoice 01, with matching supplier, invoice number, dates, and amounts. It should not be registered again.
- **Invoice 08:** The extracted tax amount was reconciled against the source tax summaries and invoice total. The corrected value passed financial validation.
- **Invoice 09:** The extracted total differs from the calculated total by ¥1. It failed financial validation and must be reviewed.
- **Invoice 10:** The supplier is not present in the supplied accounting partner master, so registration is blocked pending an approved partner record.
- **Invoice 12:** The extracted supplier name varies slightly from the partner master name, although the registration number matches. The supplier match should be reviewed.

These results demonstrate why structured extraction alone is insufficient for safe accounting registration.

**Testing**

The automated test suite passed with **56 tests**. Tests cover document ingestion, extraction normalization, supplier matching, date validation, financial checks, duplicate detection, registration, and the command-line launcher.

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

The application maps its validated invoice model into the API's expected request structure. If a required line-item unit is missing, the application blocks registration rather than inventing a value.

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

## AI API cost estimate

The selected model is `qwen/qwen3.8-27b`. The Groq pricing used for this estimate is:

| Usage | Price |
|---|---:|
| Input tokens | $0.80 per 1 million tokens |
| Output tokens | $4.00 per 1 million tokens |

For initial budgeting, I assume an average of **20,000 input tokens and 3,000 output tokens per invoice**. This is a planning assumption that includes extraction prompts, invoice content, line-item batches, and structured responses. Actual usage must be measured from API responses.

Estimated AI cost per invoice:

- Input: 20,000 × $0.80 / 1,000,000 = $0.016
- Output: 3,000 × $4.00 / 1,000,000 = $0.012
- **Estimated total: $0.028 per invoice**

| Monthly invoice volume | Estimated AI cost |
|---:|---:|
| 12 invoices | $0.34 |
| 1,000 invoices | $28 |
| 5,000 invoices | $140 |
| 10,000 invoices | $280 |

I would reserve an additional 25% for retries, unusually complex invoices, and variation in document length.

| Monthly invoice volume | AI budget including 25% allowance |
|---:|---:|
| 1,000 invoices | $35 |
| 5,000 invoices | $175 |
| 10,000 invoices | $350 |

These figures are estimates, not actual measured bills. Scanned documents, large line-item collections, repeated extraction attempts, and poor-quality images can increase token consumption. The final cost should be recalculated using actual input and output token usage recorded for representative invoices.

## Infrastructure and operating cost

For a small initial deployment, I would use the following indicative monthly planning budget:

| Component | Estimated monthly cost |
|---|---:|
| Small application server / VPS | $10–30 |
| Basic document storage and backups | $5–20 |
| SQLite and local processing | Included in application hosting |
| AI API at 1,000 invoices | Approximately $35 |
| **Estimated total at 1,000 invoices/month** | **$50–85** |

At 5,000 invoices per month, the estimated combined budget would be approximately **$190–225**, using the same infrastructure allowance and the AI budget above.

These infrastructure figures are preliminary budgeting allowances, not supplier quotations. Actual hosting, storage, backup, monitoring, network, and security costs depend on the selected deployment provider and retention requirements.

Development labor, taxes, enterprise support, and the cost of a human review team are excluded.

## Main limitations and risks

- **Model errors:** AI may misread supplier details, dates, amounts, or line items. Evidence-based validation and human review reduce this risk.
- **Model availability:** The selected Qwen model is listed by Groq as a Preview model. A production deployment should evaluate a stable supported alternative before depending on it.
- **Image quality:** Low-resolution scans, handwriting, skewed pages, and unusual layouts can reduce extraction accuracy.
- **Large documents:** Large invoices require batching, which increases processing time and API requests.
- **Rate limits:** Free-tier API limits can interrupt processing. During testing, some invoices experienced significant delays due to rate limits and retries. Production deployment needs an appropriate service plan, retry policies, and request monitoring.
- **Duplicate registration:** The supplied API's in-memory storage and non-atomic duplicate checks are not sufficient for concurrent production workloads.
- **Data protection:** Sending invoice content to an external AI provider requires an appropriate data-processing and privacy review.
- **Operational resilience:** Production deployment needs persistent job tracking, structured logs, monitoring, backups, and recovery procedures.
- **Human review:** Low-confidence or conflicting information should be reviewed rather than automatically registered.

## Production improvements

For a production system, I would introduce persistent accounting integration, idempotency protection, a review dashboard, user authentication, audit logs, secure document storage, monitoring, and a controlled retry mechanism.

I would also benchmark extraction accuracy, actual token consumption, processing time, and cost across representative invoices before selecting a production model and capacity plan.

# 8. What you would do with another 8 hours

With another eight hours, I would prioritize the following:

1. Build a simple human-review interface showing the source document alongside extracted invoice fields and line items.
2. Add field-level correction and revalidation before registration.
3. Add confidence-based review rules and clearer handling of missing or uncertain fields.
4. Improve the evaluation report with field-level extraction accuracy, financial validation results, supplier matching outcomes, and documented failure cases across all 12 invoices.
5. Improve handling of unusual invoice layouts, handwritten marks, and low-quality scans.
6. Add more integration tests for API errors, duplicate registration, and recovery scenarios.
7. Improve operational logging and document processing reports.
8. Finalize deployment instructions, production cost estimates based on measured usage, and a short demonstration of the complete workflow.