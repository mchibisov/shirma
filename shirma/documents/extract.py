"""Извлечение текста из txt, docx, pdf."""

import zipfile
from io import BytesIO
from pathlib import PurePath
from typing import Final

from docx import Document as open_docx
from docx.oxml.ns import qn
from pypdf import PdfReader

from shirma.documents.service import MAX_TEXT_LENGTH, normalize_text

MAX_FILE_SIZE: Final = 5 * 1024 * 1024
# Пределы распаковки: защита от архивных бомб.
MAX_DOCX_ENTRIES: Final = 1000
MAX_DOCX_UNPACKED: Final = 50 * 1024 * 1024
MAX_DOCX_XML: Final = 20 * 1024 * 1024
MAX_PDF_PAGES: Final = 500
MAX_PDF_CONTENT: Final = 10 * 1024 * 1024

# Так начинаются OLE-контейнеры: старый .doc и .docx, защищённый паролем.
_OLE_MAGIC: Final = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

_BROKEN: Final = "Не удалось прочитать файл: он повреждён или не соответствует расширению."
_BOMB: Final = "Файл слишком велик после распаковки и не будет обработан."
_TOO_LONG: Final = f"В файле больше {MAX_TEXT_LENGTH} знаков. Разделите его на части."

# Свойства абзацев и удалённые правки; Fallback повторяет содержимое надписей.
_SKIPPED_TAGS: Final = frozenset(
    {
        qn("w:pPr"),
        qn("w:rPr"),
        qn("w:del"),
        qn("w:moveFrom"),
        "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback",
    }
)
_CHARS: Final = {qn("w:tab"): "\t", qn("w:br"): "\n", qn("w:cr"): "\n", qn("w:noBreakHyphen"): "-"}


class ExtractError(Exception):
    """Из файла нельзя получить текст; сообщение можно показать пользователю."""


def extract_text(filename: str, data: bytes) -> str:
    """Вернуть текст файла ``.txt``, ``.docx`` или ``.pdf`` с переводами строк ``\\n``.

    PDF читается только по текстовому слою. При любой проблеме бросается
    :class:`ExtractError`.
    """
    extractor = _EXTRACTORS.get(PurePath(filename).suffix.lower())
    if extractor is None:
        raise ExtractError("Поддерживаются только файлы .txt, .docx и .pdf.")
    if len(data) > MAX_FILE_SIZE:
        raise ExtractError("Файл больше 5 МБ.")
    if not data:
        raise ExtractError("Файл пустой.")

    try:
        text = extractor(data)
    except ExtractError:
        raise
    except Exception:
        # Текст исключения библиотеки может содержать куски файла.
        raise ExtractError(_BROKEN) from None

    # Одиночные суррогаты и нули ломают дальнейшую обработку.
    text = text.encode("utf-8", "ignore").decode("utf-8").replace("\x00", "")
    text = normalize_text(text)
    if not text.strip():
        raise ExtractError("В файле нет текста.")
    if len(text) > MAX_TEXT_LENGTH:
        raise ExtractError(_TOO_LONG)
    return text


def _from_txt(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = data.decode("utf-16")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1251")
    if any(char < " " and char not in "\t\n\r\f" for char in text):
        raise ExtractError("Это не текстовый файл или он повреждён.")
    return text


def _from_docx(data: bytes) -> str:
    if data.startswith(_OLE_MAGIC):
        raise ExtractError(
            "Файл защищён паролем или сохранён в старом формате .doc. "
            "Снимите пароль и сохраните как .docx."
        )
    _check_archive(data)
    body = open_docx(BytesIO(data)).element.body
    return _node_text(body).rstrip("\n")


def _check_archive(data: bytes) -> None:
    """Проверить заявленные размеры до распаковки.

    ``zipfile`` не читает из записи больше заявленного размера, поэтому
    занизить его и обойти проверку нельзя.
    """
    with zipfile.ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
    if len(entries) > MAX_DOCX_ENTRIES:
        raise ExtractError(_BOMB)
    if any(entry.flag_bits & 0x1 for entry in entries):
        raise ExtractError("Файл защищён паролем. Снимите пароль и загрузите снова.")
    # Для bzip2 и lzma zipfile не ограничивает распаковку; Word их не использует.
    allowed = {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}
    if any(entry.compress_type not in allowed for entry in entries):
        raise ExtractError(_BROKEN)
    unpacked = sum(entry.file_size for entry in entries)
    xml = sum(
        entry.file_size for entry in entries if entry.filename.lower().endswith((".xml", ".rels"))
    )
    if unpacked > MAX_DOCX_UNPACKED or xml > MAX_DOCX_XML:
        raise ExtractError(_BOMB)


def _node_text(node) -> str:
    """Текст узла WordprocessingML: абзацы построчно, ячейки через табуляцию."""
    tag = node.tag
    if tag in _SKIPPED_TAGS:
        return ""
    if tag == qn("w:t"):
        return node.text or ""
    if tag in _CHARS:
        return _CHARS[tag]
    if tag == qn("w:tr"):
        cells = (_node_text(child).rstrip("\n") for child in node)
        # У свойств строки текста нет, пустые ячейки табуляцию сохраняют.
        row = [
            text
            for child, text in zip(node, cells, strict=True)
            if child.tag not in {qn("w:trPr"), qn("w:tblPrEx")}
        ]
        return "\t".join(row) + "\n"
    text = "".join(_node_text(child) for child in node)
    return text + "\n" if tag == qn("w:p") else text


def _from_pdf(data: bytes) -> str:
    reader = PdfReader(BytesIO(data))
    if reader.is_encrypted:
        raise ExtractError("PDF зашифрован. Снимите защиту и загрузите снова.")
    if len(reader.pages) > MAX_PDF_PAGES:
        raise ExtractError(f"В PDF больше {MAX_PDF_PAGES} страниц.")

    pages: list[str] = []
    content_size = 0
    text_size = 0
    for page in reader.pages:
        contents = page.get_contents()
        if contents is not None:
            content_size += len(contents.get_data())
        if content_size > MAX_PDF_CONTENT:
            raise ExtractError(_BOMB)
        text = page.extract_text().strip()
        if text:
            pages.append(text)
            text_size += len(text)
        if text_size > MAX_TEXT_LENGTH:
            raise ExtractError(_TOO_LONG)

    if not pages:
        raise ExtractError(
            "В PDF нет текстового слоя (похоже на скан). Распознавание картинок не поддерживается."
        )
    return "\n".join(pages)


_EXTRACTORS: Final = {".txt": _from_txt, ".docx": _from_docx, ".pdf": _from_pdf}
