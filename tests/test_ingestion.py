from pathlib import Path
from invoice_intake.ingestion.document_loader import ingest_document

BASE = Path(__file__).resolve().parents[1] / "invoices"


def test_digital_pdf_text_layer():
    doc = ingest_document(BASE / "invoice_01.pdf", work_dir="/tmp/invoice-test-render")
    assert len(doc.pages) == 1
    assert doc.pages[0].extraction_method == "text_layer"
    assert "YM-2026-0107" in doc.pages[0].text


def test_two_page_pdf_keeps_both_pages():
    doc = ingest_document(BASE / "invoice_02.pdf", work_dir="/tmp/invoice-test-render")
    assert len(doc.pages) == 2
    assert all(p.extraction_method == "text_layer" for p in doc.pages)


def test_scanned_pdf_is_rendered():
    doc = ingest_document(BASE / "invoice_09.pdf", work_dir="/tmp/invoice-test-render")
    assert len(doc.pages) == 1
    assert doc.pages[0].extraction_method == "rendered_image"
    assert Path(doc.pages[0].image_path).exists()


def test_jpeg_is_normalized():
    doc = ingest_document(BASE / "invoice_04.jpg", work_dir="/tmp/invoice-test-render")
    assert doc.pages[0].extraction_method == "image_file"
    assert Path(doc.pages[0].image_path).exists()
