from pathlib import Path
import io
import pymupdf
from PIL import Image
from invoice_intake.config import get_settings
from invoice_intake.schemas import DocumentPage, IngestedDocument

SUPPORTED = {".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff"}


def _resize_image(source: bytes, destination: Path, max_dimension: int) -> None:
    with Image.open(io.BytesIO(source)) as image:
        image = image.convert("RGB")
        image.thumbnail((max_dimension, max_dimension))
        destination.parent.mkdir(parents=True, exist_ok=True)
        image.save(destination, format="JPEG", quality=88, optimize=True)


def ingest_document(path: str | Path, work_dir: str | Path = "data/rendered") -> IngestedDocument:
    """Extract digital PDF text; render scanned PDF pages and normalize image files."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(path)
    if path.suffix.lower() not in SUPPORTED:
        raise ValueError(f"Unsupported file type: {path.suffix}")

    settings = get_settings()
    work_dir = Path(work_dir) / path.stem
    pages: list[DocumentPage] = []
    warnings: list[str] = []

    if path.suffix.lower() == ".pdf":
        pdf = pymupdf.open(path)
        if pdf.is_encrypted:
            raise ValueError(f"Encrypted PDF cannot be opened: {path.name}")
        for index, page in enumerate(pdf, start=1):
            text = page.get_text("text").strip()
            if text:
                pages.append(DocumentPage(page_number=index, text=text,
                                          extraction_method="text_layer"))
            else:
                pixmap = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)
                img_path = work_dir / f"page-{index:03d}.jpg"
                _resize_image(pixmap.tobytes("png"), img_path, settings.max_image_dimension)
                pages.append(DocumentPage(page_number=index, image_path=str(img_path),
                                          extraction_method="rendered_image"))
        pdf.close()
        if all(not p.text for p in pages):
            warnings.append("PDF has no usable text layer; vision extraction is required.")
    else:
        img_path = work_dir / f"{path.stem}.jpg"
        _resize_image(path.read_bytes(), img_path, settings.max_image_dimension)
        pages.append(DocumentPage(page_number=1, image_path=str(img_path),
                                  extraction_method="image_file"))

    if not pages:
        raise ValueError(f"No pages found in {path.name}")
    return IngestedDocument(filename=path.name, file_type=path.suffix.lower().lstrip("."),
                            pages=pages, warnings=warnings)
