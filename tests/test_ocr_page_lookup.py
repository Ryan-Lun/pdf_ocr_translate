import json
from pathlib import Path

import fitz

from app.services import ocr


def test_load_page_json_data_uses_filename_for_legacy_page_index(tmp_path: Path):
    json_dir = tmp_path / "ocr_json"
    json_dir.mkdir()
    path = json_dir / "document_p004_res_with_pdf_coords.json"
    path.write_text(json.dumps({"input_path": "page-4.png"}), encoding="utf-8")

    result = ocr.load_page_json_data(tmp_path, 3)

    assert result["input_path"] == "page-4.png"


def test_load_page_json_data_uses_rendered_image_when_page_has_no_ocr_json(tmp_path: Path):
    image_dir = tmp_path / "images"
    image_dir.mkdir()
    image_path = image_dir / "editor_page_0004.png"
    image_path.write_bytes(b"rendered page")

    result = ocr.load_page_json_data(tmp_path, 3)

    assert result["input_path"] == str(image_path)


def test_load_page_json_data_renders_unprocessed_pdf_page_for_region_ocr(tmp_path: Path):
    job_dir = tmp_path / ("a" * 32)
    job_dir.mkdir()
    source_pdf_path = job_dir / f"{job_dir.name}.pdf"
    document = fitz.open()
    try:
        document.new_page()
        document.new_page()
        document.new_page()
        document.save(source_pdf_path)
    finally:
        document.close()

    result = ocr.load_page_json_data(job_dir, 2)

    image_path = Path(result["input_path"])
    assert image_path.name == "editor_page_0003.png"
    assert image_path.exists()
    assert result["page_index_0based"] == 2
