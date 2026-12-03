from pathlib import Path

import fitz
import pandas as pd
import pytest
from docx import Document

from app.services.document_parser import DocumentParseError, parse_document


def test_pdf_text_and_page_numbers_are_preserved(tmp_path: Path) -> None:
    path = tmp_path / "reference.pdf"
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), "page one equipment information")
    page = document.new_page()
    page.insert_text((72, 72), "page two fuel information")
    document.save(path)
    document.close()

    parsed = parse_document(path)

    assert parsed.file_type == "pdf"
    assert "[頁碼 1]" in parsed.text
    assert "[頁碼 2]" in parsed.text
    assert "page two fuel information" in parsed.text


def test_docx_paragraphs_and_tables_are_preserved(tmp_path: Path) -> None:
    path = tmp_path / "reference.docx"
    document = Document()
    document.add_heading("設備資訊", level=1)
    document.add_paragraph("鍋爐用於製程加熱。")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "燃料"
    table.rows[0].cells[1].text = "天然氣"
    document.save(path)

    parsed = parse_document(path)

    assert "## 設備資訊" in parsed.text
    assert "鍋爐用於製程加熱。" in parsed.text
    assert "燃料 | 天然氣" in parsed.text


def test_xlsx_reads_all_sheets_and_keeps_column_mapping(tmp_path: Path) -> None:
    path = tmp_path / "reference.xlsx"
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        pd.DataFrame({"設備": ["鍋爐"], "燃料": ["天然氣"]}).to_excel(
            writer, sheet_name="設備清單", index=False
        )
        pd.DataFrame({"月份": ["一月"], "用量": [100]}).to_excel(
            writer, sheet_name="用量", index=False
        )

    parsed = parse_document(path)

    assert "[工作表: 設備清單]" in parsed.text
    assert "[工作表: 用量]" in parsed.text
    assert "欄位: 設備 | 燃料" in parsed.text
    assert "資料: 鍋爐 | 天然氣" in parsed.text
    assert "欄位: 月份 | 用量" in parsed.text


@pytest.mark.parametrize("filename", ["reference.txt", "reference.exe"])
def test_unsupported_extension_is_rejected(tmp_path: Path, filename: str) -> None:
    path = tmp_path / filename
    path.write_text("not supported", encoding="utf-8")

    with pytest.raises(DocumentParseError, match="僅支援"):
        parse_document(path)


def test_empty_pdf_is_rejected_without_claiming_success(tmp_path: Path) -> None:
    path = tmp_path / "empty.pdf"
    document = fitz.open()
    document.new_page()
    document.save(path)
    document.close()

    with pytest.raises(DocumentParseError, match="圖片型 PDF"):
        parse_document(path)
