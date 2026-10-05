from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from app.services.batch import (
    _write_required_glossary_hits_from_key_map,
    build_batch_items,
    build_edits_payload_from_translations,
    build_translations_from_jsonl_text,
    resolve_batch_prompt,
    translate_texts_for_region,
)
from app.services import batch, job_store, realtime_translate, state, translation_memory, translation_post_edit


@pytest.fixture(autouse=True)
def _disable_sql_translation_memory_by_default(monkeypatch):
    monkeypatch.setattr(state, "TRANSLATION_MEMORY_ENABLED", False)


def test_table_paragraph_blocks_are_skipped_when_merged_cells_exist():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": [],
            "rec_polys": [],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "表格段落",
                    "block_bbox": [10, 10, 90, 90],
                    "should_translate": True,
                    "block_label": "text",
                }
            ],
            "table_res_list": [
                {
                    "cell_box_list": [[0, 0, 100, 100]],
                    "merged_cells": [
                        {
                            "cell_box": [10, 10, 90, 90],
                            "merged_text": "表格段落",
                            "should_translate": True,
                        }
                    ],
                }
            ],
        }
    }

    items, alias_map, key_map, prefilled = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        pp_pages=pp_pages,
    )

    assert [item["custom_id"] for item in items] == ["p0000-c0000"]
    assert alias_map == {}
    assert key_map == {
        "p0000-c0000": {
            "source_text": "表格段落",
            "source_normalized": "表格段落",
        }
    }
    assert prefilled == {}


def test_build_batch_items_preserves_chinese_sentence_punctuation_in_prompt():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": ["產品已完成檢查。"],
            "rec_polys": [
                [[0, 0], [100, 0], [100, 20], [0, 20]],
            ],
        }
    ]

    items, _, key_map, _ = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        pp_pages={},
        document_mode="scanned",
    )

    assert items[0]["body"]["messages"][1]["content"] == "產品已完成檢查。"
    assert key_map == {
        "p0000-l0000": {
            "source_text": "產品已完成檢查。",
            "source_normalized": "產品已完成檢查.",
        }
    }


def test_edits_payload_does_not_duplicate_table_paragraph_blocks():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": [],
            "rec_polys": [],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "表格段落",
                    "block_bbox": [10, 10, 90, 90],
                    "should_translate": True,
                    "block_label": "text",
                }
            ],
            "table_res_list": [
                {
                    "cell_box_list": [[0, 0, 100, 100]],
                    "merged_cells": [
                        {
                            "cell_box": [10, 10, 90, 90],
                            "merged_text": "表格段落",
                            "should_translate": True,
                        }
                    ],
                }
            ],
        }
    }
    translations = {
        "p0000-b0000": "translated paragraph",
        "p0000-c0000": "translated cell",
    }

    payload = build_edits_payload_from_translations(
        ocr_pages,
        translations,
        pp_pages=pp_pages,
    )

    boxes = payload["pages"][0]["boxes"]
    assert len(boxes) == 1
    assert boxes[0]["id"] == 100000
    assert boxes[0]["text"] == "translated cell"
    assert boxes[0]["auto_generated"] is True


def test_table_merged_cells_win_over_overlapping_paragraph_blocks():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": [],
            "rec_polys": [],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "重疊段落",
                    "block_bbox": [0, 0, 200, 20],
                    "should_translate": True,
                    "block_label": "text",
                }
            ],
            "table_res_list": [
                {
                    "cell_box_list": [[150, 0, 250, 20]],
                    "merged_cells": [
                        {
                            "cell_box": [150, 0, 250, 20],
                            "merged_text": "表格內容",
                            "should_translate": True,
                        }
                    ],
                }
            ],
        }
    }

    items, _, key_map, _ = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        pp_pages=pp_pages,
    )

    assert [item["custom_id"] for item in items] == ["p0000-c0000"]
    assert key_map == {
        "p0000-c0000": {
            "source_text": "表格內容",
            "source_normalized": "表格內容",
        }
    }


def test_form_mode_prefers_merged_cells_over_paragraph_blocks_and_ocr_lines():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": ["表格 OCR 行"],
            "rec_polys": [
                [[10, 10], [90, 10], [90, 30], [10, 30]],
            ],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "段落區塊",
                    "block_bbox": [0, 0, 120, 40],
                    "should_translate": True,
                    "block_label": "text",
                }
            ],
            "table_res_list": [
                {
                    "cell_box_list": [[0, 0, 120, 40]],
                    "merged_cells": [
                        {
                            "cell_box": [10, 10, 90, 30],
                            "merged_text": "表格合併儲存格",
                            "should_translate": True,
                        }
                    ],
                }
            ],
        }
    }

    items, _, key_map, _ = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        pp_pages=pp_pages,
        document_mode="form",
    )

    assert [item["custom_id"] for item in items] == ["p0000-c0000"]
    assert key_map == {
        "p0000-c0000": {
            "source_text": "表格合併儲存格",
            "source_normalized": "表格合併儲存格",
        }
    }


def test_form_mode_payload_prefers_merged_cells_over_paragraph_blocks_and_ocr_lines():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": ["表格 OCR 行"],
            "rec_polys": [
                [[10, 10], [90, 10], [90, 30], [10, 30]],
            ],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "段落區塊",
                    "block_bbox": [0, 0, 120, 40],
                    "should_translate": True,
                    "block_label": "text",
                }
            ],
            "table_res_list": [
                {
                    "cell_box_list": [[0, 0, 120, 40]],
                    "merged_cells": [
                        {
                            "cell_box": [10, 10, 90, 30],
                            "merged_text": "表格合併儲存格",
                            "should_translate": True,
                        }
                    ],
                }
            ],
        }
    }
    translations = {
        "p0000-l0000": "translated line",
        "p0000-b0000": "translated block",
        "p0000-c0000": "translated cell",
    }

    payload = build_edits_payload_from_translations(
        ocr_pages,
        translations,
        pp_pages=pp_pages,
        document_mode="form",
    )

    boxes = payload["pages"][0]["boxes"]
    assert len(boxes) == 1
    assert boxes[0]["id"] == 100000
    assert boxes[0]["text"] == "translated cell"


def test_general_document_mode_skips_bilingual_merged_cells_for_batch_items():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": [],
            "rec_polys": [],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "表格內容",
                    "block_bbox": [10, 10, 90, 90],
                    "should_translate": False,
                    "block_label": "table",
                }
            ],
            "table_res_list": [
                {
                    "cell_box_list": [[0, 0, 100, 100]],
                    "merged_cells": [
                        {
                            "cell_box": [10, 10, 90, 90],
                            "merged_text": "表格內容 mixed",
                            "should_translate": True,
                        }
                    ],
                }
            ],
        }
    }

    items, alias_map, key_map, prefilled = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        pp_pages=pp_pages,
        document_mode="general",
    )

    assert items == []
    assert alias_map == {}
    assert key_map == {}
    assert prefilled == {}


def test_general_document_mode_keeps_chinese_only_merged_cells_for_batch_items():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": [],
            "rec_polys": [],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "表格內容",
                    "block_bbox": [10, 10, 90, 90],
                    "should_translate": False,
                    "block_label": "table",
                }
            ],
            "table_res_list": [
                {
                    "cell_box_list": [[0, 0, 100, 100]],
                    "merged_cells": [
                        {
                            "cell_box": [10, 10, 90, 90],
                            "merged_text": "表格內容",
                            "should_translate": True,
                        }
                    ],
                }
            ],
        }
    }

    items, alias_map, key_map, prefilled = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        pp_pages=pp_pages,
        document_mode="general",
    )

    assert [item["custom_id"] for item in items] == ["p0000-c0000"]
    assert alias_map == {}
    assert key_map == {
        "p0000-c0000": {
            "source_text": "表格內容",
            "source_normalized": "表格內容",
        }
    }
    assert prefilled == {}


def test_general_document_mode_skips_bilingual_merged_cells_for_edits_payload():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": [],
            "rec_polys": [],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "表格內容",
                    "block_bbox": [10, 10, 90, 90],
                    "should_translate": False,
                    "block_label": "table",
                }
            ],
            "table_res_list": [
                {
                    "cell_box_list": [[0, 0, 100, 100]],
                    "merged_cells": [
                        {
                            "cell_box": [10, 10, 90, 90],
                            "merged_text": "表格內容 mixed",
                            "should_translate": True,
                        }
                    ],
                }
            ],
        }
    }
    translations = {
        "p0000-c0000": "translated cell",
    }

    payload = build_edits_payload_from_translations(
        ocr_pages,
        translations,
        pp_pages=pp_pages,
        document_mode="general",
    )

    assert payload["pages"][0]["boxes"] == []


def test_general_document_mode_keeps_chinese_only_merged_cells_for_edits_payload():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": [],
            "rec_polys": [],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "表格內容",
                    "block_bbox": [10, 10, 90, 90],
                    "should_translate": False,
                    "block_label": "table",
                }
            ],
            "table_res_list": [
                {
                    "cell_box_list": [[0, 0, 100, 100]],
                    "merged_cells": [
                        {
                            "cell_box": [10, 10, 90, 90],
                            "merged_text": "表格內容",
                            "should_translate": True,
                        }
                    ],
                }
            ],
        }
    }
    translations = {
        "p0000-c0000": "translated cell",
    }

    payload = build_edits_payload_from_translations(
        ocr_pages,
        translations,
        pp_pages=pp_pages,
        document_mode="general",
    )

    boxes = payload["pages"][0]["boxes"]
    assert len(boxes) == 1
    assert boxes[0]["id"] == 100000
    assert boxes[0]["text"] == "translated cell"


def test_general_document_mode_merged_cells_ignore_explicit_source_language():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": [],
            "rec_polys": [],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [],
            "table_res_list": [
                {
                    "cell_box_list": [[0, 0, 100, 100]],
                    "merged_cells": [
                        {
                            "cell_box": [10, 10, 90, 90],
                            "merged_text": "English only",
                            "should_translate": True,
                        }
                    ],
                }
            ],
        }
    }

    items, alias_map, key_map, prefilled = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        pp_pages=pp_pages,
        target_lang="zh",
        source_lang="en",
        document_mode="general",
    )

    assert items == []
    assert alias_map == {}
    assert key_map == {}
    assert prefilled == {}


def test_other_document_mode_merged_cells_use_explicit_source_language():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": [],
            "rec_polys": [],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [],
            "table_res_list": [
                {
                    "cell_box_list": [[0, 0, 100, 100]],
                    "merged_cells": [
                        {
                            "cell_box": [10, 10, 90, 90],
                            "merged_text": "English only",
                            "should_translate": True,
                        }
                    ],
                }
            ],
        }
    }

    items, alias_map, key_map, prefilled = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        pp_pages=pp_pages,
        target_lang="zh",
        source_lang="en",
        document_mode="other",
    )

    assert [item["custom_id"] for item in items] == ["p0000-c0000"]
    assert alias_map == {}
    assert key_map == {
        "p0000-c0000": {
            "source_text": "English only",
            "source_normalized": "English only",
        }
    }
    assert prefilled == {}


def test_general_document_mode_keeps_chinese_missing_text_added_individually_cells():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": [],
            "rec_polys": [],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [],
            "table_res_list": [
                {
                    "cell_box_list": [[0, 0, 100, 100]],
                    "merged_cells": [
                        {
                            "cell_box": [20, 20, 80, 40],
                            "merged_text": "補漏文字",
                            "should_translate": True,
                            "original_ocr_components": [
                                {
                                    "text": "補漏文字",
                                    "box": [20, 20, 80, 40],
                                }
                            ],
                        }
                    ],
                }
            ],
        }
    }

    items, alias_map, key_map, prefilled = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        pp_pages=pp_pages,
        document_mode="general",
    )

    assert [item["custom_id"] for item in items] == ["p0000-c0000"]
    assert alias_map == {}
    assert key_map == {
        "p0000-c0000": {
            "source_text": "補漏文字",
            "source_normalized": "補漏文字",
        }
    }
    assert prefilled == {}


def test_general_document_mode_skips_ocr_lines_inside_bilingual_structured_blocks():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": ["中文段落"],
            "rec_polys": [
                [[10, 10], [90, 10], [90, 30], [10, 30]],
            ],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "中文段落 English paragraph",
                    "block_bbox": [0, 0, 120, 40],
                    "should_translate": False,
                    "block_label": "text",
                }
            ],
            "table_res_list": [],
        }
    }

    items, alias_map, key_map, prefilled = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        pp_pages=pp_pages,
        document_mode="general",
    )

    assert items == []
    assert alias_map == {}
    assert key_map == {}
    assert prefilled == {}


def test_general_document_mode_payload_skips_ocr_lines_inside_bilingual_structured_blocks():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": ["中文段落"],
            "rec_polys": [
                [[10, 10], [90, 10], [90, 30], [10, 30]],
            ],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "中文段落 English paragraph",
                    "block_bbox": [0, 0, 120, 40],
                    "should_translate": False,
                    "block_label": "text",
                }
            ],
            "table_res_list": [],
        }
    }

    payload = build_edits_payload_from_translations(
        ocr_pages,
        {"p0000-l0000": "Translated line"},
        pp_pages=pp_pages,
        document_mode="general",
    )

    assert payload["pages"][0]["boxes"] == []


def test_general_document_mode_skips_mixed_structured_blocks_for_batch_items():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": [],
            "rec_polys": [],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "骨科植入物 Orthopedic Implants",
                    "block_bbox": [0, 0, 120, 40],
                    "should_translate": True,
                    "block_label": "text",
                }
            ],
            "table_res_list": [],
        }
    }

    items, alias_map, key_map, prefilled = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        pp_pages=pp_pages,
        document_mode="general",
    )

    assert items == []
    assert alias_map == {}
    assert key_map == {}
    assert prefilled == {}


def test_general_document_mode_payload_skips_mixed_structured_blocks():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": [],
            "rec_polys": [],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "骨科植入物 Orthopedic Implants",
                    "block_bbox": [0, 0, 120, 40],
                    "should_translate": True,
                    "block_label": "text",
                }
            ],
            "table_res_list": [],
        }
    }

    payload = build_edits_payload_from_translations(
        ocr_pages,
        {"p0000-b0000": "Translated bilingual block"},
        pp_pages=pp_pages,
        document_mode="general",
    )

    assert payload["pages"][0]["boxes"] == []


def test_general_document_mode_keeps_ocr_lines_when_mixed_structured_block_is_skipped():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": ["骨科植入物"],
            "rec_polys": [
                [[10, 10], [90, 10], [90, 30], [10, 30]],
            ],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "骨科植入物 Orthopedic Implants",
                    "block_bbox": [0, 0, 120, 40],
                    "should_translate": True,
                    "block_label": "text",
                }
            ],
            "table_res_list": [],
        }
    }

    items, alias_map, key_map, prefilled = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        pp_pages=pp_pages,
        document_mode="general",
    )

    assert [item["custom_id"] for item in items] == ["p0000-l0000"]
    assert alias_map == {}
    assert key_map == {
        "p0000-l0000": {
            "source_text": "骨科植入物",
            "source_normalized": "骨科植入物",
        }
    }
    assert prefilled == {}


def test_general_document_mode_payload_keeps_ocr_lines_when_mixed_structured_block_is_skipped():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": ["骨科植入物"],
            "rec_polys": [
                [[10, 10], [90, 10], [90, 30], [10, 30]],
            ],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "骨科植入物 Orthopedic Implants",
                    "block_bbox": [0, 0, 120, 40],
                    "should_translate": True,
                    "block_label": "text",
                }
            ],
            "table_res_list": [],
        }
    }

    payload = build_edits_payload_from_translations(
        ocr_pages,
        {"p0000-l0000": "Orthopedic Implants"},
        pp_pages=pp_pages,
        document_mode="general",
    )

    boxes = payload["pages"][0]["boxes"]
    assert len(boxes) == 1
    assert boxes[0]["id"] == 0
    assert boxes[0]["text"] == "Orthopedic Implants"


def test_general_force_translate_mode_keeps_bilingual_structured_blocks_for_batch_items():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": ["中文段落"],
            "rec_polys": [
                [[10, 10], [90, 10], [90, 30], [10, 30]],
            ],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "中文段落 English paragraph",
                    "block_bbox": [0, 0, 120, 40],
                    "should_translate": False,
                    "block_label": "text",
                }
            ],
            "table_res_list": [],
        }
    }

    items, alias_map, key_map, prefilled = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        pp_pages=pp_pages,
        document_mode="general_force",
    )

    assert [item["custom_id"] for item in items] == ["p0000-b0000"]
    assert alias_map == {}
    assert key_map == {
        "p0000-b0000": {
            "source_text": "中文段落 English paragraph",
            "source_normalized": "中文段落 English paragraph",
        }
    }
    assert prefilled == {}


def test_general_force_uses_merged_cells_when_pp_structure_is_a_table_block():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": [],
            "rec_polys": [],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "<html><table>整頁表格內容</table></html>",
                    "block_bbox": [0, 0, 1000, 1000],
                    "should_translate": True,
                    "block_label": "table",
                }
            ],
            "table_res_list": [
                {
                    "cell_box_list": [[0, 0, 1000, 1000]],
                    "merged_cells": [
                        {
                            "cell_box": [100, 100, 900, 140],
                            "merged_text": "實際表格段落",
                            "should_translate": True,
                        }
                    ],
                }
            ],
        }
    }

    items, _, key_map, _ = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        pp_pages=pp_pages,
        document_mode="general_force",
    )

    assert [item["custom_id"] for item in items] == ["p0000-c0000"]
    assert list(key_map) == ["p0000-c0000"]


def test_general_force_prefers_paragraph_block_over_overlapping_merged_cell():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": [],
            "rec_polys": [],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "完整段落內容",
                    "block_bbox": [100, 100, 300, 140],
                    "should_translate": True,
                    "block_label": "text",
                }
            ],
            "table_res_list": [
                {
                    "cell_box_list": [[0, 0, 20, 20]],
                    "merged_cells": [
                        {
                            "cell_box": [110, 105, 290, 135],
                            "merged_text": "表格切分段落內容",
                            "should_translate": True,
                        }
                    ],
                }
            ],
        }
    }

    items, _, key_map, _ = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        pp_pages=pp_pages,
        document_mode="general_force",
    )

    assert [item["custom_id"] for item in items] == ["p0000-b0000"]
    assert list(key_map) == ["p0000-b0000"]


def test_general_force_writeback_prefers_paragraph_block_over_overlapping_merged_cell():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": [],
            "rec_polys": [],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "完整段落內容",
                    "block_bbox": [100, 100, 300, 140],
                    "should_translate": True,
                    "block_label": "text",
                }
            ],
            "table_res_list": [
                {
                    "cell_box_list": [[0, 0, 20, 20]],
                    "merged_cells": [
                        {
                            "cell_box": [110, 105, 290, 135],
                            "merged_text": "表格切分段落內容",
                            "should_translate": True,
                        }
                    ],
                }
            ],
        }
    }

    payload = build_edits_payload_from_translations(
        ocr_pages,
        {
            "p0000-b0000": "translated paragraph",
            "p0000-c0000": "translated cell",
        },
        pp_pages=pp_pages,
        document_mode="general_force",
    )

    boxes = payload["pages"][0]["boxes"]
    assert len(boxes) == 1
    assert boxes[0]["id"] == 200000
    assert boxes[0]["text"] == "translated paragraph"


def test_general_force_translate_mode_keeps_bilingual_structured_blocks_for_payload():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": ["中文段落"],
            "rec_polys": [
                [[10, 10], [90, 10], [90, 30], [10, 30]],
            ],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "中文段落 English paragraph",
                    "block_bbox": [0, 0, 120, 40],
                    "should_translate": False,
                    "block_label": "text",
                }
            ],
            "table_res_list": [],
        }
    }

    payload = build_edits_payload_from_translations(
        ocr_pages,
        {"p0000-b0000": "Translated bilingual block"},
        pp_pages=pp_pages,
        document_mode="general_force",
    )

    boxes = payload["pages"][0]["boxes"]
    assert len(boxes) == 1
    assert boxes[0]["id"] == 200000
    assert boxes[0]["text"] == "Translated bilingual block"


def test_general_force_translate_mode_skips_overlapping_header_ocr_line_for_batch_items():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": ["UnitedOrthopedicCorporation聯合骨科器材股份有限公司", "聯合骨科器材股份有限公司"],
            "rec_polys": [
                [[206, 131], [1011, 131], [1011, 176], [206, 176]],
                [[559, 342], [1087, 342], [1087, 386], [559, 386]],
            ],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "UnitedOrthopedicCorporation聯合骨科器材股份有限公司",
                    "block_bbox": [209.8, 137.1, 1006.4, 169.3],
                    "should_translate": False,
                    "block_label": "header",
                }
            ],
            "table_res_list": [],
        }
    }

    items, _, key_map, _ = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        pp_pages=pp_pages,
        document_mode="general_force",
    )

    assert [item["custom_id"] for item in items] == ["p0000-b0000", "p0000-l0001"]
    assert "p0000-l0000" not in key_map


def test_general_force_translate_mode_skips_overlapping_header_ocr_line_for_payload():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": ["UnitedOrthopedicCorporation聯合骨科器材股份有限公司", "聯合骨科器材股份有限公司"],
            "rec_polys": [
                [[206, 131], [1011, 131], [1011, 176], [206, 176]],
                [[559, 342], [1087, 342], [1087, 386], [559, 386]],
            ],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "UnitedOrthopedicCorporation聯合骨科器材股份有限公司",
                    "block_bbox": [209.8, 137.1, 1006.4, 169.3],
                    "should_translate": False,
                    "block_label": "header",
                }
            ],
            "table_res_list": [],
        }
    }

    payload = build_edits_payload_from_translations(
        ocr_pages,
        {
            "p0000-b0000": "United Orthopedic Corporation",
            "p0000-l0000": "United Orthopedic Corporation",
            "p0000-l0001": "United Orthopedic Corporation",
        },
        pp_pages=pp_pages,
        document_mode="general_force",
    )

    boxes = payload["pages"][0]["boxes"]
    assert [box["id"] for box in boxes] == [1, 200000]


def test_scanned_document_mode_uses_ocr_lines_for_batch_items():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": ["掃描文字", "Scan text"],
            "rec_polys": [
                [[0, 0], [10, 0], [10, 10], [0, 10]],
                [[20, 0], [30, 0], [30, 10], [20, 10]],
            ],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "不應使用的段落",
                    "block_bbox": [0, 0, 100, 20],
                    "should_translate": True,
                    "block_label": "text",
                }
            ]
        }
    }

    items, alias_map, key_map, prefilled = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        pp_pages=pp_pages,
        document_mode="scanned",
    )

    assert [item["custom_id"] for item in items] == ["p0000-l0000"]
    assert alias_map == {}
    assert key_map == {
        "p0000-l0000": {
            "source_text": "掃描文字",
            "source_normalized": "掃描文字",
        }
    }
    assert prefilled == {}


def test_form_mode_uses_target_lang_scoped_translation_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(state, "TRANSLATION_MEMORY_PATH", tmp_path / "translation_memory.json")
    monkeypatch.setattr(state, "PDF_OVERLAY_ENABLE_TRANSLATION_MEMORY", True)
    now_ts = time.time()
    memory = {
        translation_memory.make_tm_key("表格內容", "en", "form"): {
            "source_text": "表格內容",
            "source_normalized": "表格內容",
            "target_text": "table content",
            "target_lang": "en",
            "document_mode": "form",
            "created_at": now_ts,
            "last_used": now_ts,
            "source": "batch",
            "count": 1,
        }
    }
    state.TRANSLATION_MEMORY_PATH.write_text(
        json.dumps(memory, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    ocr_pages = [{"page_index_0based": 0, "rec_texts": ["表格內容"], "rec_polys": []}]
    items, alias_map, key_map, prefilled = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        target_lang="en",
        document_mode="form",
    )

    assert items == []
    assert alias_map == {}
    assert key_map == {}
    assert prefilled == {"p0000-l0000": "table content"}

    items, alias_map, key_map, prefilled = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        target_lang="ja",
        document_mode="form",
    )

    assert [item["custom_id"] for item in items] == ["p0000-l0000"]
    assert alias_map == {}
    assert key_map == {
        "p0000-l0000": {
            "source_text": "表格內容",
            "source_normalized": "表格內容",
        }
    }
    assert prefilled == {}


def test_overlay_can_disable_translation_memory_prefill(tmp_path, monkeypatch):
    monkeypatch.setattr(state, "TRANSLATION_MEMORY_PATH", tmp_path / "translation_memory.json")
    monkeypatch.setattr(state, "PDF_OVERLAY_ENABLE_TRANSLATION_MEMORY", False)
    now_ts = time.time()
    memory = {
        translation_memory.make_tm_key("表格內容", "en", "form"): {
            "source_text": "表格內容",
            "source_normalized": "表格內容",
            "target_text": "table content",
            "target_lang": "en",
            "document_mode": "form",
            "created_at": now_ts,
            "last_used": now_ts,
            "source": "batch",
            "count": 1,
        }
    }
    state.TRANSLATION_MEMORY_PATH.write_text(
        json.dumps(memory, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    ocr_pages = [{"page_index_0based": 0, "rec_texts": ["表格內容"], "rec_polys": []}]
    items, alias_map, key_map, prefilled = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        target_lang="en",
        document_mode="form",
    )

    assert [item["custom_id"] for item in items] == ["p0000-l0000"]
    assert alias_map == {}
    assert key_map == {
        "p0000-l0000": {
            "source_text": "表格內容",
            "source_normalized": "表格內容",
        }
    }
    assert prefilled == {}



def test_edits_payload_marks_prefilled_tm_boxes():
    payload = build_edits_payload_from_translations(
        [
            {
                "page_index_0based": 0,
                "rec_texts": ["確認設備是否正常。", "操作人員必須配戴乾淨棉手套。"],
                "rec_polys": [
                    [[0, 0], [100, 0], [100, 20], [0, 20]],
                    [[0, 30], [100, 30], [100, 50], [0, 50]],
                ],
            }
        ],
        {
            "p0000-l0000": "Confirm whether the equipment is operating normally.",
            "p0000-l0001": "Operators must wear clean cotton gloves.",
        },
        target_lang="en",
        source_lang="zh-tw",
        document_mode="form",
        prefilled_ids={"p0000-l0000"},
    )

    boxes = payload["pages"][0]["boxes"]
    assert boxes[0]["tm_prefilled"] is True
    assert "tm_prefilled" not in boxes[1]

def test_form_mode_edits_payload_includes_tm_metadata():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": [],
            "rec_polys": [],
        }
    ]
    pp_pages = {
        0: {
            "table_res_list": [
                {
                    "cell_box_list": [[0, 0, 100, 100]],
                    "merged_cells": [
                        {
                            "cell_box": [10, 10, 90, 90],
                            "merged_text": "表格內容",
                            "should_translate": True,
                        }
                    ],
                }
            ],
        }
    }

    payload = build_edits_payload_from_translations(
        ocr_pages,
        {"p0000-c0000": "table content"},
        pp_pages=pp_pages,
        target_lang="en",
        document_mode="form",
    )

    box = payload["pages"][0]["boxes"][0]
    assert box["tm_source_text"] == "表格內容"
    assert box["tm_source_normalized"] == "表格內容"
    assert box["tm_target_lang"] == "en"
    assert box["tm_document_mode"] == "form"


def test_scanned_document_mode_writes_back_to_ocr_boxes():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": ["掃描文字"],
            "rec_polys": [
                [[0, 0], [10, 0], [10, 10], [0, 10]],
            ],
        }
    ]

    payload = build_edits_payload_from_translations(
        ocr_pages,
        {"p0000-l0000": "translated scan"},
        pp_pages={},
        document_mode="scanned",
    )

    boxes = payload["pages"][0]["boxes"]
    assert len(boxes) == 1
    assert boxes[0]["id"] == 0
    assert boxes[0]["text"] == "translated scan"


def test_scanned_document_mode_collects_english_ocr_lines_for_chinese_target():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": ["Inspection item", "中文說明"],
            "rec_polys": [
                [[0, 0], [10, 0], [10, 10], [0, 10]],
                [[20, 0], [30, 0], [30, 10], [20, 10]],
            ],
        }
    ]

    items, alias_map, key_map, prefilled = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        target_lang="zh",
        document_mode="scanned",
    )

    assert [item["custom_id"] for item in items] == ["p0000-l0000"]
    assert alias_map == {}
    assert key_map == {
        "p0000-l0000": {
            "source_text": "Inspection item",
            "source_normalized": "Inspection item",
        }
    }
    assert prefilled == {}


def test_scanned_document_mode_writes_back_english_source_for_chinese_target():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": ["Inspection item"],
            "rec_polys": [
                [[0, 0], [10, 0], [10, 10], [0, 10]],
            ],
        }
    ]

    payload = build_edits_payload_from_translations(
        ocr_pages,
        {"p0000-l0000": "檢查項目"},
        pp_pages={},
        target_lang="zh",
        document_mode="scanned",
    )

    boxes = payload["pages"][0]["boxes"]
    assert len(boxes) == 1
    assert boxes[0]["id"] == 0
    assert boxes[0]["text"] == "檢查項目"
    assert boxes[0]["tm_source_text"] == "Inspection item"
    assert boxes[0]["tm_target_lang"] == "zh"


def test_zh_target_prompt_requires_traditional_chinese():
    prompt = resolve_batch_prompt("zh")
    assert "Traditional Chinese" in prompt
    assert "Never use Simplified Chinese characters" in prompt
    assert "never replace punctuation marks" in prompt
    assert "do NOT guess, normalize, autocorrect" in prompt
    assert "Glossary entries override this rule" in prompt


def test_zh_cn_target_prompt_requires_simplified_chinese():
    prompt = resolve_batch_prompt("zh-cn")
    assert "Simplified Chinese" in prompt
    assert "Use Simplified Chinese characters only" in prompt
    assert "Never use Traditional Chinese characters" in prompt


def test_english_target_prompt_rejects_ocr_guessing():
    prompt = resolve_batch_prompt("en")
    assert "do NOT guess, normalize, autocorrect" in prompt
    assert "Do NOT infer specific meanings" in prompt
    assert "preserve the original source term" in prompt


def test_custom_batch_prompt_still_gets_source_fidelity_guard():
    prompt = resolve_batch_prompt("en", "Use concise legal wording.")
    assert prompt.startswith("Use concise legal wording.")
    assert "do NOT guess, normalize, autocorrect" in prompt


def test_general_mode_chart_blocks_fall_back_to_ocr_lines_for_batch_items():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": ["圖表標題", "X軸標籤", "Y軸標籤"],
            "rec_polys": [
                [[0, 0], [100, 0], [100, 20], [0, 20]],
                [[0, 30], [100, 30], [100, 50], [0, 50]],
                [[0, 60], [100, 60], [100, 80], [0, 80]],
            ],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "圖表標題\nX軸標籤\nY軸標籤",
                    "block_bbox": [0, 0, 120, 100],
                    "should_translate": True,
                    "block_label": "chart",
                }
            ],
            "table_res_list": [],
        }
    }

    items, _, key_map, _ = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        pp_pages=pp_pages,
        document_mode="general",
    )

    assert [item["custom_id"] for item in items] == [
        "p0000-l0000",
        "p0000-l0001",
        "p0000-l0002",
    ]
    assert key_map == {
        "p0000-l0000": {
            "source_text": "圖表標題",
            "source_normalized": "圖表標題",
        },
        "p0000-l0001": {
            "source_text": "X軸標籤",
            "source_normalized": "X軸標籤",
        },
        "p0000-l0002": {
            "source_text": "Y軸標籤",
            "source_normalized": "Y軸標籤",
        },
    }


def test_general_mode_chart_blocks_fall_back_to_ocr_lines_for_edits_payload():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": ["圖表標題", "X軸標籤"],
            "rec_polys": [
                [[0, 0], [100, 0], [100, 20], [0, 20]],
                [[0, 30], [100, 30], [100, 50], [0, 50]],
            ],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "圖表標題\nX軸標籤",
                    "block_bbox": [0, 0, 120, 60],
                    "should_translate": True,
                    "block_label": "chart",
                }
            ],
            "table_res_list": [],
        }
    }

    payload = build_edits_payload_from_translations(
        ocr_pages,
        {
            "p0000-l0000": "chart title",
            "p0000-l0001": "x axis",
            "p0000-b0000": "should not be used",
        },
        pp_pages=pp_pages,
        document_mode="general",
    )

    boxes = payload["pages"][0]["boxes"]
    assert len(boxes) == 2
    assert [box["id"] for box in boxes] == [0, 1]
    assert [box["text"] for box in boxes] == ["chart title", "x axis"]


def test_document_terms_dedupe_short_labels_with_trailing_colon():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": [],
            "rec_polys": [],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [],
            "table_res_list": [
                {
                    "cell_box_list": [[0, 0, 120, 60]],
                    "merged_cells": [
                        {
                            "cell_box": [0, 0, 60, 20],
                            "merged_text": "檢查頻率：",
                            "should_translate": True,
                        },
                        {
                            "cell_box": [0, 20, 60, 40],
                            "merged_text": "檢查頻率",
                            "should_translate": True,
                        },
                    ],
                }
            ],
        }
    }

    items, alias_map, key_map, prefilled = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        pp_pages=pp_pages,
        document_mode="form",
    )

    assert [item["custom_id"] for item in items] == ["p0000-c0000"]
    assert alias_map == {"p0000-c0001": "p0000-c0000"}
    assert key_map == {
        "p0000-c0000": {
            "source_text": "檢查頻率",
            "source_normalized": "檢查頻率",
        }
    }
    assert items[0]["body"]["messages"][1]["content"] == "檢查頻率"
    assert prefilled == {}


def test_document_terms_prefill_short_label_from_canonical_tm(tmp_path, monkeypatch):
    monkeypatch.setattr(state, "TRANSLATION_MEMORY_PATH", tmp_path / "translation_memory.json")
    monkeypatch.setattr(state, "PDF_OVERLAY_ENABLE_TRANSLATION_MEMORY", True)
    now_ts = time.time()
    memory = {
        translation_memory.make_tm_key(
            "檢查頻率",
            "en",
            "form",
            source_normalized="檢查頻率",
        ): {
            "source_text": "檢查頻率",
            "source_normalized": "檢查頻率",
            "target_text": "inspection frequency",
            "target_lang": "en",
            "document_mode": "form",
            "created_at": now_ts,
            "last_used": now_ts,
            "source": "editor",
            "count": 1,
        }
    }
    state.TRANSLATION_MEMORY_PATH.write_text(
        json.dumps(memory, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": [],
            "rec_polys": [],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [],
            "table_res_list": [
                {
                    "cell_box_list": [[0, 0, 120, 60]],
                    "merged_cells": [
                        {
                            "cell_box": [0, 0, 60, 20],
                            "merged_text": "檢查頻率：",
                            "should_translate": True,
                        }
                    ],
                }
            ],
        }
    }

    items, alias_map, key_map, prefilled = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        pp_pages=pp_pages,
        document_mode="form",
    )

    assert items == []
    assert alias_map == {}
    assert key_map == {}
    assert prefilled == {"p0000-c0000": "inspection frequency"}


def test_document_terms_restore_trailing_colon_in_payload():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": [],
            "rec_polys": [],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [],
            "table_res_list": [
                {
                    "cell_box_list": [[0, 0, 120, 60]],
                    "merged_cells": [
                        {
                            "cell_box": [0, 0, 60, 20],
                            "merged_text": "檢查頻率：",
                            "should_translate": True,
                        },
                        {
                            "cell_box": [0, 20, 60, 40],
                            "merged_text": "檢查頻率",
                            "should_translate": True,
                        },
                    ],
                }
            ],
        }
    }

    payload = build_edits_payload_from_translations(
        ocr_pages,
        {
            "p0000-c0000": "inspection frequency",
            "p0000-c0001": "inspection frequency",
        },
        pp_pages=pp_pages,
        document_mode="form",
    )

    boxes = payload["pages"][0]["boxes"]
    assert [box["text"] for box in boxes] == ["inspection frequency:", "inspection frequency"]
    assert [box["tm_source_normalized"] for box in boxes] == ["檢查頻率", "檢查頻率"]


def test_build_batch_items_orders_page_content_by_visual_flow_across_blocks_and_cells():
    ocr_pages = [
        {
            "page_index_0based": 7,
            "rec_texts": [],
            "rec_polys": [],
        }
    ]
    pp_pages = {
        7: {
            "parsing_res_list": [
                {
                    "block_content": "Table3各廠牌使用cage材質及Thickness比較",
                    "block_bbox": [0, 0, 300, 20],
                    "should_translate": True,
                    "block_label": "text",
                },
                {
                    "block_content": "2.1.4Cage材質:Cp Ti",
                    "block_bbox": [0, 120, 300, 150],
                    "should_translate": True,
                    "block_label": "text",
                },
            ],
            "table_res_list": [
                {
                    "cell_box_list": [[0, 30, 300, 110]],
                    "merged_cells": [
                        {
                            "cell_box": [0, 40, 80, 60],
                            "merged_text": "材質",
                            "should_translate": True,
                        },
                        {
                            "cell_box": [90, 40, 170, 60],
                            "merged_text": "品牌",
                            "should_translate": True,
                        },
                        {
                            "cell_box": [180, 40, 280, 60],
                            "merged_text": "產品名",
                            "should_translate": True,
                        },
                    ],
                }
            ],
        }
    }

    items, _, _, _ = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        pp_pages=pp_pages,
        document_mode="general_force",
    )

    assert [item["custom_id"] for item in items] == [
        "p0007-b0000",
        "p0007-c0000",
        "p0007-c0001",
        "p0007-c0002",
        "p0007-b0001",
    ]


def test_build_edits_payload_keeps_source_text_metadata_for_general_force():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": [],
            "rec_polys": [],
        }
    ]
    pp_pages = {
        0: {
            "parsing_res_list": [
                {
                    "block_content": "原始段落內容",
                    "block_bbox": [0, 0, 120, 40],
                    "should_translate": True,
                    "block_label": "text",
                }
            ],
            "table_res_list": [],
        }
    }

    payload = build_edits_payload_from_translations(
        ocr_pages,
        {"p0000-b0000": "Translated paragraph"},
        pp_pages=pp_pages,
        target_lang="en",
        document_mode="general_force",
    )

    box = payload["pages"][0]["boxes"][0]
    assert box["tm_source_text"] == "原始段落內容"
    assert box["tm_target_lang"] == "en"
    assert box["tm_document_mode"] == "general_force"


def test_translate_texts_for_region_adds_required_glossary_term_instructions(monkeypatch):
    captured: dict[str, str] = {}

    class FakeResponse:
        output_text = "<term id=\"0001\">Regulation</term>"

    class FakeResponses:
        @staticmethod
        def create(*, model, instructions, input):
            captured["model"] = model
            captured["instructions"] = instructions
            captured["input"] = input
            return FakeResponse()

    class FakeClient:
        responses = FakeResponses()

    monkeypatch.setattr("app.services.batch.get_azure_client", lambda: FakeClient())

    outputs = translate_texts_for_region(
        ["品質系統規範"],
        target_lang="en",
        source_lang="zh",
        model_name="fake-model",
        system_prompt="translate",
        glossary_entries=[("品質系統規範", "Quality System Regulation")],
    )

    assert outputs == ["Quality System Regulation"]
    assert captured["model"] == "fake-model"
    assert "Use the following terminology when applicable:" in captured["instructions"]
    assert "品質系統規範 -> Quality System Regulation" in captured["instructions"]
    assert "Required glossary terms use this format" in captured["instructions"]
    assert "The approved glossary term must be used exactly as written" in captured["instructions"]
    assert "You may reposition the entire required glossary term" in captured["instructions"]
    assert "Legacy protected glossary tokens may also appear" in captured["instructions"]
    assert captured["input"] == '<term id="0001">Quality System Regulation</term>'
    assert "[[[GLOSSARY_TERM_" not in captured["input"]


def test_translate_texts_for_region_reference_only_is_optional_not_required(monkeypatch):
    captured: dict[str, str] = {}
    reference_entry = batch.glossary.DepartmentGlossaryEntry(
        entry_id=1,
        library_id=2,
        source_lang="zh",
        target_lang="en",
        source_term="測試",
        target_term="test",
        status=batch.glossary.STATUS_ACTIVE,
        validation_type=batch.glossary.VALIDATION_TYPE_REFERENCE_ONLY,
    )

    class FakeResponse:
        output_text = "Testing conditions"

    class FakeResponses:
        @staticmethod
        def create(*, model, instructions, input):
            captured["instructions"] = instructions
            captured["input"] = input
            return FakeResponse()

    class FakeClient:
        responses = FakeResponses()

    monkeypatch.setattr("app.services.batch.get_azure_client", lambda: FakeClient())

    outputs = translate_texts_for_region(
        ["測試條件"],
        target_lang="en",
        source_lang="zh",
        model_name="fake-model",
        system_prompt="translate",
        glossary_entries=[reference_entry],
    )

    assert outputs == ["Testing conditions"]
    assert "Required glossary terms use this format" not in captured["instructions"]
    assert "Use the following terminology when applicable" not in captured["instructions"]
    assert "Optional Reference Terminology" in captured["instructions"]
    assert "測試 -> test" in captured["instructions"]
    assert "<term" not in captured["input"]


def test_translate_texts_for_region_reverses_glossary_for_chinese_target(monkeypatch):
    captured: dict[str, str] = {}

    class FakeResponse:
        output_text = '<term id="0001">批号</term>'

    class FakeResponses:
        @staticmethod
        def create(*, model, instructions, input):
            captured["instructions"] = instructions
            captured["input"] = input
            return FakeResponse()

    class FakeClient:
        responses = FakeResponses()

    monkeypatch.setattr("app.services.batch.get_azure_client", lambda: FakeClient())

    outputs = translate_texts_for_region(
        ["Batch No."],
        target_lang="zh",
        source_lang="en",
        model_name="fake-model",
        system_prompt="translate",
        glossary_entries=[("批號", "Batch No.")],
    )

    assert outputs == ["批號"]
    assert "Batch No. -> 批號" in captured["instructions"]
    assert "批號 -> Batch No." not in captured["instructions"]
    assert captured["input"] == '<term id="0001">批號</term>'


def test_build_batch_items_records_required_glossary_term_metadata():
    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": ["外觀形狀", "製程規範"],
            "rec_polys": [
                [[0, 0], [10, 0], [10, 10], [0, 10]],
                [[20, 0], [30, 0], [30, 10], [20, 10]],
            ],
        }
    ]

    items, _, key_map, _ = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[("外觀", "Appearance"), ("製程規範", "Process Specification")],
        source_lang="zh",
        target_lang="en",
        document_mode="scanned",
    )

    assert items[0]["body"]["messages"][1]["content"] == '<term id="0001">Appearance</term>形狀'
    assert items[1]["body"]["messages"][1]["content"] == '<term id="0001">Process Specification</term>'
    assert key_map["p0000-l0000"]["required_glossary_terms"] == [
        {"id": "0001", "source": "外觀", "target": "Appearance"}
    ]
    assert key_map["p0000-l0001"]["required_glossary_terms"] == [
        {"id": "0001", "source": "製程規範", "target": "Process Specification"}
    ]



def test_write_required_glossary_hits_from_batch_key_map(tmp_path):
    key_map = {
        "p0000-l0000": {
            "required_glossary_terms": [
                {"id": "0001", "source": "外觀", "target": "Appearance"},
                {"id": "0002", "source": "製程規範", "target": "Process Specification"},
            ]
        },
        "p0000-l0001": {
            "required_glossary_terms": [
                {"id": "0001", "source": "外觀", "target": "Appearance"},
            ]
        },
    }

    path = _write_required_glossary_hits_from_key_map(tmp_path, key_map)

    assert path.name == "glossary_hits.json"
    assert json.loads(path.read_text(encoding="utf-8")) == [
        {
            "source_term": "外觀",
            "approved_term": "Appearance",
            "count": 2,
            "locations": ["p0000-l0000", "p0000-l0001"],
        },
        {
            "source_term": "製程規範",
            "approved_term": "Process Specification",
            "count": 1,
            "locations": ["p0000-l0000"],
        },
    ]


def test_build_translations_from_jsonl_text_restores_required_glossary_with_key_map():
    raw_text = "\n".join(
        [
            json.dumps(
                {
                    "custom_id": "p0000-l0000",
                    "response": {
                        "body": {
                            "choices": [
                                {
                                    "message": {
                                        "content": 'The <term id="0001">Visual Appearance</term> shape was checked.'
                                    }
                                }
                            ]
                        }
                    },
                }
            )
        ]
    )

    translations = build_translations_from_jsonl_text(
        raw_text,
        key_map={
            "p0000-l0000": {
                "source_text": "外觀形狀",
                "source_normalized": "外觀形狀",
                "required_glossary_terms": [
                    {"id": "0001", "source": "外觀", "target": "Appearance"}
                ],
            }
        },
    )

    assert translations == {"p0000-l0000": "The Appearance shape was checked."}


def test_pdf_batch_typed_glossary_metadata_keeps_lexical_and_reference_separate():
    lexical_entry = batch.glossary.DepartmentGlossaryEntry(
        entry_id=1,
        library_id=2,
        source_lang="zh",
        target_lang="en",
        source_term="腐蝕",
        target_term="corrosion",
        status=batch.glossary.STATUS_ACTIVE,
        validation_type=batch.glossary.VALIDATION_TYPE_LEXICAL_REQUIRED,
    )
    reference_entry = batch.glossary.DepartmentGlossaryEntry(
        entry_id=2,
        library_id=2,
        source_lang="zh",
        target_lang="en",
        source_term="測試",
        target_term="test",
        status=batch.glossary.STATUS_ACTIVE,
        validation_type=batch.glossary.VALIDATION_TYPE_REFERENCE_ONLY,
    )

    items, _, key_map, _ = build_batch_items(
        [
            {
                "page_index_0based": 0,
                "rec_texts": ["避免腐蝕。", "測試條件"],
                "rec_polys": [],
            }
        ],
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[lexical_entry, reference_entry],
        source_lang="zh",
        target_lang="en",
        document_mode="scanned",
    )

    assert '<term id="0001">corrosion</term>' in items[0]["body"]["messages"][1]["content"]
    assert "required_glossary_terms" not in key_map["p0000-l0000"]
    assert key_map["p0000-l0000"]["lexical_glossary_terms"] == [
        {"id": "0001", "source": "腐蝕", "target": "corrosion"}
    ]
    assert "<term" not in items[1]["body"]["messages"][1]["content"]
    assert "required_glossary_terms" not in key_map["p0000-l0001"]
    assert key_map["p0000-l0001"]["reference_glossary_terms"] == [
        {"id": "ref_0001", "source": "測試", "target": "test"}
    ]
    assert "Optional Reference Terminology" in items[1]["body"]["messages"][0]["content"]


def test_build_translations_from_jsonl_text_allows_lexical_soft_miss():
    raw_text = json.dumps(
        {
            "custom_id": "p0000-l0000",
            "response": {"body": {"output_text": "Avoid corrosive gases."}},
        }
    )

    translations = build_translations_from_jsonl_text(
        raw_text,
        key_map={
            "p0000-l0000": {
                "lexical_glossary_terms": [
                    {"id": "0001", "source": "腐蝕", "target": "corrosion"}
                ],
            }
        },
    )

    assert translations == {"p0000-l0000": "Avoid corrosive gases."}


def test_realtime_parse_allows_lexical_soft_miss_but_rejects_strict_missing():
    lexical_application = batch.glossary.GlossaryApplication(
        text="避免腐蝕。",
        required_terms=(),
        lexical_terms=(
            batch.glossary.RequiredGlossaryTerm(
                id="0001",
                source="腐蝕",
                target="corrosion",
            ),
        ),
    )

    assert realtime_translate._parse_translation_chunk_output(
        "<<<p0000-l0000>>>\nAvoid corrosive gases.",
        ["p0000-l0000"],
        {"p0000-l0000": lexical_application},
    ) == {"p0000-l0000": "Avoid corrosive gases."}

    strict_application = batch.glossary.GlossaryApplication(
        text="檢查外觀。",
        required_terms=(
            batch.glossary.RequiredGlossaryTerm(
                id="0001",
                source="外觀",
                target="Appearance",
            ),
        ),
    )
    with pytest.raises(RuntimeError, match="missing required glossary terms"):
        realtime_translate._parse_translation_chunk_output(
            "<<<p0000-l0001>>>\nCheck the look.",
            ["p0000-l0001"],
            {"p0000-l0001": strict_application},
        )


def test_build_translations_from_jsonl_text_rejects_missing_required_glossary_term():
    raw_text = json.dumps(
        {
            "custom_id": "p0000-l0000",
            "response": {"body": {"output_text": "The shape was checked."}},
        }
    )

    try:
        build_translations_from_jsonl_text(
            raw_text,
            key_map={
                "p0000-l0000": {
                    "required_glossary_terms": [
                        {"id": "0001", "source": "外觀", "target": "Appearance"}
                    ],
                }
            },
        )
    except RuntimeError as exc:
        assert "missing required glossary terms" in str(exc)
        assert "Appearance" in str(exc)
    else:
        raise AssertionError("missing required glossary term should fail")


def test_translate_texts_for_region_auto_source_uses_english_for_simplified_chinese_target(monkeypatch):
    captured: dict[str, str] = {}

    class FakeResponse:
        output_text = "检查项目"

    class FakeResponses:
        @staticmethod
        def create(*, model, instructions, input):
            captured["input"] = input
            return FakeResponse()

    class FakeClient:
        responses = FakeResponses()

    monkeypatch.setattr("app.services.batch.get_azure_client", lambda: FakeClient())

    outputs = translate_texts_for_region(
        ["Inspection item"],
        target_lang="zh-cn",
        source_lang="auto",
        model_name="fake-model",
        system_prompt="",
        glossary_entries=[],
    )

    assert outputs == ["检查项目"]
    assert captured["input"] == "Inspection item"


def _tm_result(
    source_text: str,
    *,
    exact_match: translation_memory.TranslationMemoryMatch | None = None,
    fuzzy_references: list[translation_memory.TranslationMemoryMatch] | None = None,
) -> translation_memory.TranslationMemoryRetrievalResult:
    return translation_memory.TranslationMemoryRetrievalResult(
        source_text=source_text,
        source_normalized=translation_memory.normalize_source_text(source_text),
        source_lang="zh-tw",
        target_lang="en",
        document_mode="form",
        exact_match=exact_match,
        fuzzy_references=fuzzy_references or [],
        semantic_references=[],
    )


def _tm_match(
    *,
    entry_id: int,
    match_type: str,
    source_text: str,
    target_text: str,
    score: float,
) -> translation_memory.TranslationMemoryMatch:
    return translation_memory.TranslationMemoryMatch(
        entry_id=entry_id,
        match_type=match_type,
        source_text=source_text,
        source_normalized=translation_memory.normalize_source_text(source_text),
        target_text=target_text,
        source_lang="zh-tw",
        target_lang="en",
        document_mode="form",
        score=score,
    )


def test_pdf_batch_uses_sql_tm_exact_match_as_prefill(monkeypatch):
    monkeypatch.setattr(state, "PDF_OVERLAY_ENABLE_TRANSLATION_MEMORY", True)
    monkeypatch.setattr(state, "TRANSLATION_MEMORY_ENABLED", True)
    exact = _tm_match(
        entry_id=101,
        match_type="byte_exact",
        source_text="確認設備是否正常。",
        target_text="Confirm whether the equipment is operating normally.",
        score=1.0,
    )
    calls: list[str] = []

    def fake_retrieve_sql(source_text, **kwargs):
        calls.append(str(source_text))
        return _tm_result(str(source_text), exact_match=exact)

    monkeypatch.setattr(translation_memory, "retrieve_sql", fake_retrieve_sql)
    exact_reuse_ids: list[list[int]] = []
    monkeypatch.setattr(
        translation_memory,
        "record_exact_reuse",
        lambda entry_ids: exact_reuse_ids.append(list(entry_ids)),
    )

    items, alias_map, key_map, prefilled = build_batch_items(
        [
            {
                "page_index_0based": 0,
                "rec_texts": ["確認設備是否正常。"],
                "rec_polys": [],
            }
        ],
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        target_lang="en",
        source_lang="zh-tw",
        document_mode="form",
    )

    assert calls == ["確認設備是否正常。"]
    assert items == []
    assert alias_map == {}
    assert key_map == {}
    assert prefilled == {
        "p0000-l0000": "Confirm whether the equipment is operating normally."
    }
    assert exact_reuse_ids == []


def test_pdf_batch_auto_source_lang_can_match_imported_zh_tw_sql_tm(monkeypatch):
    monkeypatch.setattr(state, "PDF_OVERLAY_ENABLE_TRANSLATION_MEMORY", True)
    monkeypatch.setattr(state, "TRANSLATION_MEMORY_ENABLED", True)
    exact = _tm_match(
        entry_id=102,
        match_type="byte_exact",
        source_text="確認設備是否正常。",
        target_text="Confirm whether the equipment is operating normally.",
        score=1.0,
    )
    source_lang_calls: list[str] = []

    def fake_retrieve_sql(source_text, **kwargs):
        source_lang_calls.append(str(kwargs.get("source_lang") or ""))
        if kwargs.get("source_lang") == "zh-tw":
            return _tm_result(str(source_text), exact_match=exact)
        return _tm_result(str(source_text))

    monkeypatch.setattr(translation_memory, "retrieve_sql", fake_retrieve_sql)
    monkeypatch.setattr(
        translation_memory,
        "record_exact_reuse",
        lambda entry_ids: None,
    )

    items, _, _, prefilled = build_batch_items(
        [
            {
                "page_index_0based": 0,
                "rec_texts": ["確認設備是否正常。"],
                "rec_polys": [],
            }
        ],
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        target_lang="en",
        source_lang="auto",
        document_mode="form",
    )

    assert source_lang_calls == ["auto", "zh", "zh-tw"]
    assert items == []
    assert prefilled == {
        "p0000-l0000": "Confirm whether the equipment is operating normally."
    }


def test_pdf_batch_generic_zh_source_lang_can_match_imported_zh_tw_sql_tm(monkeypatch):
    monkeypatch.setattr(state, "PDF_OVERLAY_ENABLE_TRANSLATION_MEMORY", True)
    monkeypatch.setattr(state, "TRANSLATION_MEMORY_ENABLED", True)
    exact = _tm_match(
        entry_id=103,
        match_type="byte_exact",
        source_text="確認設備是否正常。",
        target_text="Confirm whether the equipment is operating normally.",
        score=1.0,
    )
    source_lang_calls: list[str] = []

    def fake_retrieve_sql(source_text, **kwargs):
        source_lang_calls.append(str(kwargs.get("source_lang") or ""))
        if kwargs.get("source_lang") == "zh-tw":
            return _tm_result(str(source_text), exact_match=exact)
        return _tm_result(str(source_text))

    monkeypatch.setattr(translation_memory, "retrieve_sql", fake_retrieve_sql)
    monkeypatch.setattr(
        translation_memory,
        "record_exact_reuse",
        lambda entry_ids: None,
    )

    items, _, _, prefilled = build_batch_items(
        [
            {
                "page_index_0based": 0,
                "rec_texts": ["確認設備是否正常。"],
                "rec_polys": [],
            }
        ],
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        target_lang="en",
        source_lang="zh",
        document_mode="other",
    )

    assert source_lang_calls == ["zh", "zh-tw"]
    assert items == []
    assert prefilled == {
        "p0000-l0000": "Confirm whether the equipment is operating normally."
    }


def test_pdf_batch_injects_sql_tm_fuzzy_reference_into_segment_payload(monkeypatch):
    monkeypatch.setattr(state, "PDF_OVERLAY_ENABLE_TRANSLATION_MEMORY", True)
    monkeypatch.setattr(state, "TRANSLATION_MEMORY_ENABLED", True)
    fuzzy = _tm_match(
        entry_id=202,
        match_type="fuzzy",
        source_text="確認首件半成品尺寸是否符合製程規範。",
        target_text=(
            "Confirm whether the first semi-finished product dimensions comply "
            "with the process specification."
        ),
        score=0.91,
    )
    monkeypatch.setattr(
        translation_memory,
        "retrieve_sql",
        lambda source_text, **kwargs: _tm_result(
            str(source_text),
            fuzzy_references=[fuzzy],
        ),
    )
    reference_use_ids: list[list[int]] = []
    monkeypatch.setattr(
        translation_memory,
        "record_reference_use",
        lambda entry_ids: reference_use_ids.append(list(entry_ids)),
    )

    items, alias_map, key_map, prefilled = build_batch_items(
        [
            {
                "page_index_0based": 0,
                "rec_texts": ["確認首件成品尺寸是否符合製程規範。"],
                "rec_polys": [],
            }
        ],
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        target_lang="en",
        source_lang="zh-tw",
        document_mode="form",
    )

    assert [item["custom_id"] for item in items] == ["p0000-l0000"]
    assert alias_map == {}
    assert prefilled == {}
    user_content = items[0]["body"]["messages"][1]["content"]
    system_content = items[0]["body"]["messages"][0]["content"]
    assert "Current source text" in user_content
    assert "確認首件成品尺寸是否符合製程規範。" in user_content
    assert "Translation Memory references" in user_content
    assert fuzzy.source_text in user_content
    assert fuzzy.target_text in user_content
    assert "cannot override the current source text" in system_content
    assert "Required Glossary Term" in system_content
    tm_references = key_map["p0000-l0000"]["translation_memory_references"]
    assert tm_references[0]["entry_id"] == 202
    assert reference_use_ids == []


def test_pdf_batch_writes_tm_match_and_reference_artifacts(monkeypatch, tmp_path):
    monkeypatch.setattr(state, "PDF_OVERLAY_ENABLE_TRANSLATION_MEMORY", True)
    monkeypatch.setattr(state, "TRANSLATION_MEMORY_ENABLED", True)
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    exact = _tm_match(
        entry_id=501,
        match_type="byte_exact",
        source_text="確認設備是否正常。",
        target_text="Confirm whether the equipment is operating normally.",
        score=1.0,
    )
    fuzzy = _tm_match(
        entry_id=502,
        match_type="fuzzy",
        source_text="確認首件半成品尺寸是否符合製程規範。",
        target_text="Confirm whether the first semi-finished product dimensions comply with the Process Specification.",
        score=0.91,
    )

    def fake_retrieve_sql(source_text, **kwargs):
        if str(source_text) == "確認設備是否正常。":
            return _tm_result(str(source_text), exact_match=exact)
        return _tm_result(str(source_text), fuzzy_references=[fuzzy])

    monkeypatch.setattr(translation_memory, "retrieve_sql", fake_retrieve_sql)
    monkeypatch.setattr(translation_memory, "record_exact_reuse", lambda entry_ids: None)
    monkeypatch.setattr(translation_memory, "record_reference_use", lambda entry_ids: None)

    collector = translation_memory.create_artifact_collector()
    items, _, _, prefilled = build_batch_items(
        [
            {
                "page_index_0based": 0,
                "rec_texts": [
                    "確認設備是否正常。",
                    "確認首件成品尺寸是否符合製程規範。",
                ],
                "rec_polys": [],
            }
        ],
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        target_lang="en",
        source_lang="zh",
        document_mode="form",
        tm_artifact_collector=collector,
    )
    translation_memory.write_tm_artifacts(job_dir, collector)

    assert items[0]["custom_id"] == "p0000-l0001"
    assert prefilled == {
        "p0000-l0000": "Confirm whether the equipment is operating normally."
    }
    matches = json.loads((job_dir / "tm_matches.json").read_text(encoding="utf-8"))
    references = json.loads((job_dir / "tm_references.json").read_text(encoding="utf-8"))
    assert matches == [
        {
            "segment_id": "p0000-l0000",
            "source_text": "確認設備是否正常。",
            "source_normalized": "確認設備是否正常.",
            "match_type": "byte_exact",
            "entry_id": 501,
            "score": 1.0,
            "tm_source_text": "確認設備是否正常。",
            "tm_source_normalized": "確認設備是否正常.",
            "tm_target_text": "Confirm whether the equipment is operating normally.",
            "source_lang": "zh-tw",
            "target_lang": "en",
            "document_mode": "form",
        }
    ]
    assert references[0]["segment_id"] == "p0000-l0001"
    assert references[0]["entry_id"] == 502
    assert references[0]["match_type"] == "fuzzy"
    assert references[0]["score"] == 0.91
    assert references[0]["tm_target_text"].startswith("Confirm whether the first")
    assert (job_dir / "output" / "tm_matches.json").exists()
    assert (job_dir / "output" / "tm_references.json").exists()


def test_tm_artifact_usage_updates_counters_from_written_artifacts(tmp_path, monkeypatch):
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    (job_dir / "tm_matches.json").write_text(
        json.dumps([{"entry_id": 601}, {"entry_id": 602}], ensure_ascii=False),
        encoding="utf-8",
    )
    (job_dir / "tm_references.json").write_text(
        json.dumps([{"entry_id": 603}], ensure_ascii=False),
        encoding="utf-8",
    )
    exact_reuse_ids: list[list[int]] = []
    reference_use_ids: list[list[int]] = []
    monkeypatch.setattr(
        translation_memory,
        "record_exact_reuse",
        lambda entry_ids: exact_reuse_ids.append(list(entry_ids)),
    )
    monkeypatch.setattr(
        translation_memory,
        "record_reference_use",
        lambda entry_ids: reference_use_ids.append(list(entry_ids)),
    )

    translation_memory.record_artifact_usage_from_files(job_dir)

    assert exact_reuse_ids == [[601, 602]]
    assert reference_use_ids == [[603]]


def test_pdf_batch_keeps_glossary_priority_when_tm_reference_is_present(monkeypatch):
    monkeypatch.setattr(state, "PDF_OVERLAY_ENABLE_TRANSLATION_MEMORY", True)
    monkeypatch.setattr(state, "TRANSLATION_MEMORY_ENABLED", True)
    fuzzy = _tm_match(
        entry_id=303,
        match_type="fuzzy",
        source_text="作業前確認外觀是否正常。",
        target_text="Before operation, confirm whether the look is normal.",
        score=0.9,
    )
    monkeypatch.setattr(
        translation_memory,
        "retrieve_sql",
        lambda source_text, **kwargs: _tm_result(
            str(source_text),
            fuzzy_references=[fuzzy],
        ),
    )
    monkeypatch.setattr(
        translation_memory,
        "record_reference_use",
        lambda entry_ids: None,
    )

    items, _, key_map, prefilled = build_batch_items(
        [
            {
                "page_index_0based": 0,
                "rec_texts": ["作業前確認外觀。"],
                "rec_polys": [],
            }
        ],
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[("外觀", "Appearance")],
        target_lang="en",
        source_lang="zh-tw",
        document_mode="form",
    )

    assert prefilled == {}
    user_content = items[0]["body"]["messages"][1]["content"]
    assert '<term id="0001">Appearance</term>' in user_content
    assert "Required Glossary Term" in items[0]["body"]["messages"][0]["content"]
    required_terms = key_map["p0000-l0000"]["required_glossary_terms"]
    assert required_terms[0]["target"] == "Appearance"


def test_pdf_batch_does_not_retrieve_sql_tm_when_feature_flag_disabled(tmp_path, monkeypatch):
    monkeypatch.setattr(state, "TRANSLATION_MEMORY_PATH", tmp_path / "translation_memory.json")
    monkeypatch.setattr(state, "PDF_OVERLAY_ENABLE_TRANSLATION_MEMORY", True)
    monkeypatch.setattr(state, "TRANSLATION_MEMORY_ENABLED", False)

    def fail_retrieve_sql(*args, **kwargs):
        raise AssertionError(
            "SQL TM retrieval must not run when TRANSLATION_MEMORY_ENABLED is false"
        )

    monkeypatch.setattr(translation_memory, "retrieve_sql", fail_retrieve_sql)

    items, alias_map, key_map, prefilled = build_batch_items(
        [
            {
                "page_index_0based": 0,
                "rec_texts": ["確認設備是否正常。"],
                "rec_polys": [],
            }
        ],
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        target_lang="en",
        source_lang="zh-tw",
        document_mode="form",
    )

    assert [item["custom_id"] for item in items] == ["p0000-l0000"]
    assert alias_map == {}
    assert key_map["p0000-l0000"]["source_text"] == "確認設備是否正常。"
    assert prefilled == {}



def _raw_batch_output(translations: dict[str, str]) -> str:
    return "\n".join(
        json.dumps(
            {
                "custom_id": custom_id,
                "response": {"body": {"output_text": translated}},
            },
            ensure_ascii=False,
        )
        for custom_id, translated in translations.items()
    )


def _line_poly(index: int) -> list[list[int]]:
    top = index * 30
    return [[0, top], [100, top], [100, top + 20], [0, top + 20]]


def _patch_finalize_side_effects(monkeypatch, captured_edits: dict[str, object] | None = None) -> None:
    monkeypatch.setattr(batch.jobs, "write_batch_status", lambda *args, **kwargs: None)
    monkeypatch.setattr(batch.jobs, "set_job_state", lambda *args, **kwargs: None)
    monkeypatch.setattr(translation_memory, "record_artifact_usage_from_files", lambda job_dir: None)

    def fake_apply_edits(current_job_id, current_job_dir, edits_payload):
        if captured_edits is not None:
            captured_edits["payload"] = edits_payload
        return Path(current_job_dir) / "edited.pdf"

    monkeypatch.setattr(batch.ocr, "apply_edits_to_pdf", fake_apply_edits)


def test_pdf_batch_stage_2_disabled_does_not_call_post_edit(monkeypatch, tmp_path):
    monkeypatch.setattr(state, "TRANSLATION_POST_EDIT_ENABLED", False)
    captured_edits: dict[str, object] = {}
    _patch_finalize_side_effects(monkeypatch, captured_edits)
    monkeypatch.setattr(
        "app.services.batch.translation_post_edit.post_edit_texts_batch_sync",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("Stage 2 must not run when disabled")),
    )
    job_dir = tmp_path / "job"
    job_dir.mkdir()

    batch._finalize_batch_translate_job(
        job_id="d" * 32,
        job_dir=job_dir,
        ocr_pages=[
            {
                "page_index_0based": 0,
                "rec_texts": ["來源文字"],
                "rec_polys": [_line_poly(0)],
            }
        ],
        pp_pages=None,
        document_mode="form",
        target_lang="en",
        source_lang="zh-tw",
        key_map={"p0000-l0000": {"source_text": "來源文字", "source_normalized": "來源文字"}},
        alias_map={},
        prefilled={},
        raw_text=_raw_batch_output({"p0000-l0000": "Stage 1 draft."}),
        status_meta={},
        batch_id="batch-1",
    )

    boxes = captured_edits["payload"]["pages"][0]["boxes"]
    assert [box["text"] for box in boxes] == ["Stage 1 draft."]


def test_pdf_batch_stage_2_revises_llm_output_without_changing_mapping(monkeypatch, tmp_path):
    monkeypatch.setattr(state, "TRANSLATION_POST_EDIT_ENABLED", True)
    captured_edits: dict[str, object] = {}
    _patch_finalize_side_effects(monkeypatch, captured_edits)
    captured_items: list[translation_post_edit.PostEditItem] = []

    async def fake_post_edit(items, **kwargs):
        item_tuple = tuple(items)
        captured_items.extend(item_tuple)
        assert kwargs["target_lang"] == "en"
        return translation_post_edit.PostEditBatchResult(
            enabled=True,
            items=(
                translation_post_edit.PostEditResultItem(
                    "p0000-l0000",
                    "Check the Appearance of PN-88 <<UT0>> at 10 mm.",
                ),
            ),
        )

    monkeypatch.setattr(
        "app.services.batch.translation_post_edit.post_edit_texts_batch",
        fake_post_edit,
    )
    job_dir = tmp_path / "job"
    job_dir.mkdir()

    batch._finalize_batch_translate_job(
        job_id="a" * 32,
        job_dir=job_dir,
        ocr_pages=[
            {
                "page_index_0based": 0,
                "rec_texts": [
                    "檢查外觀 PN-88 <<UT0>> 10 mm。",
                    "檢查外觀 PN-88 <<UT0>> 10 mm。",
                    "確認設備是否正常。",
                ],
                "rec_polys": [_line_poly(0), _line_poly(1), _line_poly(2)],
            }
        ],
        pp_pages=None,
        document_mode="form",
        target_lang="en",
        source_lang="zh-tw",
        key_map={
            "p0000-l0000": {
                "source_text": "檢查外觀 PN-88 <<UT0>> 10 mm。",
                "source_normalized": "檢查外觀 PN-88 <<UT0>> 10 mm.",
                "required_glossary_terms": [
                    {"id": "0001", "source": "外觀", "target": "Appearance"}
                ],
            }
        },
        alias_map={"p0000-l0001": "p0000-l0000"},
        prefilled={"p0000-l0002": "Confirm whether the equipment is operating normally."},
        raw_text=_raw_batch_output(
            {"p0000-l0000": "The Appearance shape of PN-88 <<UT0>> is checked at 10 mm."}
        ),
        status_meta={},
        batch_id="batch-1",
    )

    assert [item.id for item in captured_items] == ["p0000-l0000"]
    assert captured_items[0].source_text == "檢查外觀 PN-88 <<UT0>> 10 mm。"
    assert captured_items[0].draft_text == "The Appearance shape of PN-88 <<UT0>> is checked at 10 mm."
    assert captured_items[0].required_terms[0].target == "Appearance"
    assert captured_items[0].protected_texts == ("PN-88", "<<UT0>>", "10 mm")
    artifact = json.loads((job_dir / "pdf_batch_stage_2_post_edit.json").read_text(encoding="utf-8"))
    assert artifact["items"] == [
        {
            "id": "p0000-l0000",
            "source_text": "檢查外觀 PN-88 <<UT0>> 10 mm。",
            "stage_1_draft": "The Appearance shape of PN-88 <<UT0>> is checked at 10 mm.",
            "stage_2_revised": "Check the Appearance of PN-88 <<UT0>> at 10 mm.",
            "final_text": "Check the Appearance of PN-88 <<UT0>> at 10 mm.",
            "changed": True,
            "used_fallback": False,
            "fallback_reason": None,
            "validation_warnings": [],
        }
    ]
    boxes = captured_edits["payload"]["pages"][0]["boxes"]
    assert [box["text"] for box in boxes] == [
        "Check the Appearance of PN-88 <<UT0>> at 10 mm.",
        "Check the Appearance of PN-88 <<UT0>> at 10 mm.",
        "Confirm whether the equipment is operating normally.",
    ]
    assert boxes[2]["tm_prefilled"] is True



def test_pdf_batch_stage_2_artifact_records_lexical_soft_miss(monkeypatch, tmp_path):
    monkeypatch.setattr(state, "TRANSLATION_POST_EDIT_ENABLED", True)
    captured_edits: dict[str, object] = {}
    _patch_finalize_side_effects(monkeypatch, captured_edits)
    captured_items: list[translation_post_edit.PostEditItem] = []

    async def fake_post_edit(items, **kwargs):
        item_tuple = tuple(items)
        captured_items.extend(item_tuple)
        return translation_post_edit.PostEditBatchResult(
            enabled=True,
            items=(
                translation_post_edit.PostEditResultItem(
                    "p0000-l0000",
                    "Avoid corrosive gases.",
                ),
            ),
        )

    monkeypatch.setattr(
        "app.services.batch.translation_post_edit.post_edit_texts_batch",
        fake_post_edit,
    )
    job_dir = tmp_path / "job"
    job_dir.mkdir()

    batch._finalize_batch_translate_job(
        job_id="b" * 32,
        job_dir=job_dir,
        ocr_pages=[
            {
                "page_index_0based": 0,
                "rec_texts": ["避免腐蝕。"],
                "rec_polys": [_line_poly(0)],
            }
        ],
        pp_pages=None,
        document_mode="form",
        target_lang="en",
        source_lang="zh-tw",
        key_map={
            "p0000-l0000": {
                "source_text": "避免腐蝕。",
                "source_normalized": "避免腐蝕.",
                "lexical_glossary_terms": [
                    {"id": "0001", "source": "腐蝕", "target": "corrosion"}
                ],
            }
        },
        alias_map={},
        prefilled={},
        raw_text=_raw_batch_output({"p0000-l0000": "Avoid corrosion gases."}),
        status_meta={},
        batch_id="batch-1",
    )

    assert captured_items[0].required_terms == ()
    assert captured_items[0].lexical_terms[0].target == "corrosion"
    artifact = json.loads((job_dir / "pdf_batch_stage_2_post_edit.json").read_text(encoding="utf-8"))
    assert artifact["items"][0]["used_fallback"] is False
    assert artifact["items"][0]["glossary_validation"]["soft_misses"] == [
        {"source_term": "腐蝕", "approved_term": "corrosion"}
    ]
    validation_artifact = json.loads((job_dir / "glossary_validation.json").read_text(encoding="utf-8"))
    assert validation_artifact["items"] == [
        {
            "id": "p0000-l0000",
            "source_text": "避免腐蝕。",
            "glossary_validation": {
                "strict_missing": [],
                "soft_matches": [],
                "soft_misses": [
                    {"source_term": "腐蝕", "approved_term": "corrosion"}
                ],
                "reference_only_hits": [],
            },
        }
    ]
    assert captured_edits["payload"]["pages"][0]["boxes"][0]["text"] == "Avoid corrosive gases."


def test_pdf_batch_stage_2_keeps_fuzzy_tm_as_stage_1_reference_only(monkeypatch, tmp_path):
    monkeypatch.setattr(state, "PDF_OVERLAY_ENABLE_TRANSLATION_MEMORY", True)
    monkeypatch.setattr(state, "TRANSLATION_MEMORY_ENABLED", True)
    monkeypatch.setattr(state, "TRANSLATION_POST_EDIT_ENABLED", True)
    fuzzy = _tm_match(
        entry_id=303,
        match_type="fuzzy",
        source_text="確認首件半成品尺寸是否符合製程規範。",
        target_text="Confirm whether the first semi-finished product dimensions comply with the process specification.",
        score=0.91,
    )
    monkeypatch.setattr(
        translation_memory,
        "retrieve_sql",
        lambda source_text, **kwargs: _tm_result(str(source_text), fuzzy_references=[fuzzy]),
    )
    monkeypatch.setattr(translation_memory, "record_reference_use", lambda entry_ids: None)

    ocr_pages = [
        {
            "page_index_0based": 0,
            "rec_texts": ["確認首件成品尺寸是否符合製程規範。"],
            "rec_polys": [_line_poly(0)],
        }
    ]
    items, alias_map, key_map, prefilled = build_batch_items(
        ocr_pages,
        model_name="dummy-model",
        system_prompt="translate",
        glossary_entries=[],
        target_lang="en",
        source_lang="zh-tw",
        document_mode="form",
    )
    user_content = items[0]["body"]["messages"][1]["content"]
    assert fuzzy.target_text in user_content
    assert prefilled == {}

    captured_edits: dict[str, object] = {}
    _patch_finalize_side_effects(monkeypatch, captured_edits)
    captured_items: list[translation_post_edit.PostEditItem] = []

    async def fake_post_edit(items, **kwargs):
        item_tuple = tuple(items)
        captured_items.extend(item_tuple)
        return translation_post_edit.PostEditBatchResult(
            enabled=True,
            items=tuple(
                translation_post_edit.PostEditResultItem(item.id, item.draft_text)
                for item in item_tuple
            ),
        )

    monkeypatch.setattr(
        "app.services.batch.translation_post_edit.post_edit_texts_batch",
        fake_post_edit,
    )
    job_dir = tmp_path / "job"
    job_dir.mkdir()

    batch._finalize_batch_translate_job(
        job_id="e" * 32,
        job_dir=job_dir,
        ocr_pages=ocr_pages,
        pp_pages=None,
        document_mode="form",
        target_lang="en",
        source_lang="zh-tw",
        key_map=key_map,
        alias_map=alias_map,
        prefilled=prefilled,
        raw_text=_raw_batch_output({"p0000-l0000": "Model translation for current finished product."}),
        status_meta={},
        batch_id="batch-1",
    )

    assert captured_items[0].source_text == "確認首件成品尺寸是否符合製程規範。"
    assert captured_items[0].draft_text == "Model translation for current finished product."
    assert fuzzy.target_text not in captured_items[0].draft_text
    boxes = captured_edits["payload"]["pages"][0]["boxes"]
    assert [box["text"] for box in boxes] == ["Model translation for current finished product."]


@pytest.mark.parametrize(
    "post_edit_response",
    [
        "not json",
        "{}",
        '{"p0000-l0000": ""}',
    ],
)
def test_pdf_batch_stage_2_invalid_output_fallbacks_to_stage_1(monkeypatch, tmp_path, post_edit_response):
    monkeypatch.setattr(state, "TRANSLATION_POST_EDIT_ENABLED", True)
    captured_edits: dict[str, object] = {}
    _patch_finalize_side_effects(monkeypatch, captured_edits)

    post_edit_calls: list[dict] = []

    class FakeCompletions:
        async def create(self, **kwargs):
            post_edit_calls.append(kwargs)
            message = type("Message", (), {"content": post_edit_response})()
            choice = type("Choice", (), {"message": message})()
            return type("Response", (), {"choices": [choice]})()

    class FakeChat:
        completions = FakeCompletions()

    class FakeClient:
        chat = FakeChat()

    monkeypatch.setattr(
        "app.services.translation_post_edit.openai_config.create_async_client",
        lambda: FakeClient(),
    )
    job_dir = tmp_path / "job"
    job_dir.mkdir()

    batch._finalize_batch_translate_job(
        job_id="b" * 32,
        job_dir=job_dir,
        ocr_pages=[
            {
                "page_index_0based": 0,
                "rec_texts": ["來源文字"],
                "rec_polys": [_line_poly(0)],
            }
        ],
        pp_pages=None,
        document_mode="form",
        target_lang="en",
        source_lang="zh-tw",
        key_map={"p0000-l0000": {"source_text": "來源文字", "source_normalized": "來源文字"}},
        alias_map={},
        prefilled={},
        raw_text=_raw_batch_output({"p0000-l0000": "Stage 1 draft."}),
        status_meta={},
        batch_id="batch-1",
    )

    boxes = captured_edits["payload"]["pages"][0]["boxes"]
    assert [box["text"] for box in boxes] == ["Stage 1 draft."]
    artifact = json.loads((job_dir / "pdf_batch_stage_2_post_edit.json").read_text(encoding="utf-8"))
    assert artifact["items"][0]["final_text"] == "Stage 1 draft."
    assert artifact["items"][0]["used_fallback"] is True
    assert artifact["items"][0]["fallback_reason"] in {
        "post_edit_error:JSONDecodeError",
        "missing_output_id",
        "empty_output",
    }
    assert len(post_edit_calls) == 1


def test_batch_translate_job_completes_when_all_segments_are_sql_tm_exact(monkeypatch, tmp_path):
    monkeypatch.setattr(state, "PDF_OVERLAY_ENABLE_TRANSLATION_MEMORY", True)
    monkeypatch.setattr(state, "TRANSLATION_MEMORY_ENABLED", True)
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    monkeypatch.setattr(
        batch.ocr,
        "load_ocr_pages",
        lambda current_job_dir: [
            {
                "page_index_0based": 0,
                "rec_texts": ["確認設備是否正常。"],
                "rec_polys": [],
            }
        ],
    )
    monkeypatch.setattr(batch.ocr, "load_pp_pages", lambda current_job_dir: {})
    monkeypatch.setattr(batch.glossary, "load_combined_glossary", lambda: [])
    monkeypatch.setattr(
        translation_memory,
        "retrieve_sql",
        lambda source_text, **kwargs: _tm_result(
            str(source_text),
            exact_match=_tm_match(
                entry_id=404,
                match_type="byte_exact",
                source_text=str(source_text),
                target_text="Confirm whether the equipment is operating normally.",
                score=1.0,
            ),
        ),
    )
    monkeypatch.setattr(
        translation_memory,
        "record_exact_reuse",
        lambda entry_ids: None,
    )
    monkeypatch.setattr(batch.jobs, "set_job_state", lambda *args, **kwargs: None)
    monkeypatch.setattr(batch.jobs, "write_batch_status", lambda *args, **kwargs: None)
    monkeypatch.setattr(batch.jobs, "write_batch_alias_map", lambda *args, **kwargs: None)
    monkeypatch.setattr(batch.jobs, "write_batch_prefill_map", lambda *args, **kwargs: None)
    monkeypatch.setattr(batch, "_write_batch_key_map", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        batch,
        "_write_required_glossary_hits_from_key_map",
        lambda *args, **kwargs: None,
    )
    finalized: dict[str, object] = {}
    monkeypatch.setattr(
        batch,
        "_finalize_batch_translate_job",
        lambda **kwargs: finalized.update(kwargs),
    )

    def fail_get_azure_client():
        raise AssertionError(
            "external batch request must not be created for all-exact TM jobs"
        )

    monkeypatch.setattr(batch, "get_azure_client", fail_get_azure_client)

    result = batch.run_batch_translate_job(
        "a" * 32,
        job_dir,
        config={
            "target_lang": "en",
            "source_lang": "zh-tw",
            "model": "dummy-model",
            "document_mode": "form",
            "translate_mode": "batch",
        },
    )

    assert result is True
    assert finalized["batch_id"] == "prefill_only"
    assert finalized["prefilled"] == {
        "p0000-l0000": "Confirm whether the equipment is operating normally."
    }


def test_finalize_translation_job_does_not_auto_write_sql_tm_from_llm_completion(
    app, tmp_path, monkeypatch
):
    monkeypatch.setattr(state, "PDF_OVERLAY_ENABLE_TRANSLATION_MEMORY", True)
    monkeypatch.setattr(state, "TRANSLATION_MEMORY_ENABLED", True)
    with job_store.session_scope() as session:
        session.query(job_store.TranslationMemoryEntryRecord).delete()

    job_id = "f" * 32
    job_dir = tmp_path / job_id
    job_dir.mkdir()

    monkeypatch.setattr(
        batch.ocr,
        "apply_edits_to_pdf",
        lambda current_job_id, current_job_dir, edits_payload: job_dir / "edited.pdf",
    )

    batch.finalize_translation_job(
        job_id=job_id,
        job_dir=job_dir,
        ocr_pages=[
            {
                "page_index_0based": 0,
                "rec_texts": ["確認設備是否正常。"],
                "rec_polys": [[[0, 0], [100, 0], [100, 20], [0, 20]]],
            }
        ],
        pp_pages=None,
        document_mode="form",
        target_lang="en",
        source_lang="zh-tw",
        key_map={
            "p0000-l0000": {
                "source_text": "確認設備是否正常。",
                "source_normalized": "確認設備是否正常.",
            }
        },
        translations={
            "p0000-l0000": "Confirm whether the equipment is operating normally."
        },
        status_meta={},
        backend_id="realtime-test",
    )

    entry = translation_memory.find_sql_entry(
        "確認設備是否正常。",
        source_lang="zh-tw",
        target_lang="en",
        document_mode="form",
    )
    assert entry is None
