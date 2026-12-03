from dataclasses import dataclass
from pathlib import Path
from typing import List
import zipfile

import fitz
import pandas as pd
from docx import Document


ALLOWED_EXTENSIONS = {".pdf", ".docx", ".xlsx"}


class DocumentParseError(ValueError):
    """Raised when a supported document is invalid or has no extractable text."""


@dataclass(frozen=True)
class ParsedDocument:
    file_type: str
    text: str


def _validate_file_signature(path: Path, suffix: str) -> None:
    with path.open("rb") as file:
        header = file.read(8)

    if suffix == ".pdf":
        if not header.startswith(b"%PDF"):
            raise DocumentParseError("檔案內容不是有效的 PDF。")
        return

    if not zipfile.is_zipfile(path):
        raise DocumentParseError("檔案內容不是有效的 Office 文件。")
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
    required_name = "word/document.xml" if suffix == ".docx" else "xl/workbook.xml"
    if required_name not in names:
        raise DocumentParseError("檔案格式與副檔名不一致。")


def _parse_pdf(path: Path) -> str:
    pages: List[str] = []
    try:
        with fitz.open(path) as document:
            for page_number, page in enumerate(document, start=1):
                text = page.get_text("text").strip()
                if text:
                    pages.append(f"[頁碼 {page_number}]\n{text}")
    except Exception as exc:
        raise DocumentParseError("PDF 無法解析。") from exc
    if not pages:
        raise DocumentParseError("PDF 沒有可擷取的文字；圖片型 PDF 暫不支援 OCR。")
    return "\n\n".join(pages)


def _parse_docx(path: Path) -> str:
    parts: List[str] = []
    try:
        document = Document(path)
        for paragraph in document.paragraphs:
            text = paragraph.text.strip()
            if not text:
                continue
            style_name = paragraph.style.name if paragraph.style else ""
            if style_name.startswith("Heading"):
                parts.append(f"## {text}")
            else:
                parts.append(text)

        for table_number, table in enumerate(document.tables, start=1):
            parts.append(f"[表格 {table_number}]")
            for row in table.rows:
                cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
                parts.append(" | ".join(cells))
    except Exception as exc:
        raise DocumentParseError("DOCX 無法解析。") from exc
    text = "\n".join(parts).strip()
    if not text:
        raise DocumentParseError("DOCX 沒有可擷取的文字或表格內容。")
    return text


def _parse_xlsx(path: Path) -> str:
    parts: List[str] = []
    try:
        sheets = pd.read_excel(path, sheet_name=None, engine="openpyxl")
        for sheet_name, dataframe in sheets.items():
            if dataframe.empty and len(dataframe.columns) == 0:
                continue
            parts.append(f"[工作表: {sheet_name}]")
            columns = [str(column) for column in dataframe.columns]
            parts.append("欄位: " + " | ".join(columns))
            for row in dataframe.fillna("").itertuples(index=False, name=None):
                parts.append("資料: " + " | ".join(str(value) for value in row))
    except Exception as exc:
        raise DocumentParseError("XLSX 無法解析。") from exc
    text = "\n".join(parts).strip()
    if not text:
        raise DocumentParseError("XLSX 沒有可擷取的工作表內容。")
    return text


def parse_document(path: Path) -> ParsedDocument:
    """Validate and parse one supported document into UTF-8 text."""
    suffix = path.suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise DocumentParseError("僅支援 PDF、DOCX、XLSX 文件。")
    _validate_file_signature(path, suffix)
    if suffix == ".pdf":
        text = _parse_pdf(path)
    elif suffix == ".docx":
        text = _parse_docx(path)
    else:
        text = _parse_xlsx(path)
    return ParsedDocument(file_type=suffix.lstrip("."), text=text)
