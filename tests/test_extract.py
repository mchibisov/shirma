"""Извлечение текста из txt, docx, pdf. Только синтетические данные."""

import zipfile
from io import BytesIO

import pytest
from docx import Document
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from shirma.documents.extract import MAX_FILE_SIZE, ExtractError, extract_text


def _docx(build) -> bytes:
    document = Document()
    build(document)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _pdf(content: str = "", *, password: str | None = None) -> bytes:
    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=200)
    if content:
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
        )
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 10 100 Td ({content}) Tj ET".encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
    if password is not None:
        writer.encrypt(password)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def _error(filename: str, data: bytes) -> str:
    with pytest.raises(ExtractError) as caught:
        extract_text(filename, data)
    return str(caught.value)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1251"])
def test_txt_encodings_and_newlines(encoding: str) -> None:
    data = "Привет\r\nмир".encode(encoding)

    assert extract_text("Письмо.TXT", data) == "Привет\nмир"


def test_docx_paragraphs_and_tables_in_order() -> None:
    def build(document) -> None:
        document.add_paragraph("До таблицы")
        table = document.add_table(rows=2, cols=3)
        for column, value in enumerate(["ФИО", "", "Телефон"]):
            table.cell(0, column).text = value
        table.cell(1, 0).merge(table.cell(1, 1)).text = "Объединённая"
        table.cell(1, 2).add_table(rows=1, cols=1).cell(0, 0).text = "Вложенная"
        document.add_paragraph("После таблицы")

    text = extract_text("a.docx", _docx(build))

    assert text.startswith("До таблицы\nФИО\t\tТелефон\nОбъединённая\t")
    assert text.count("Объединённая") == 1
    assert text.index("Вложенная") < text.index("После таблицы")


def test_pdf_text_layer() -> None:
    assert extract_text("a.pdf", _pdf("Synthetic text")) == "Synthetic text"


def test_scan_without_text() -> None:
    assert "скан" in _error("a.pdf", _pdf())


@pytest.mark.parametrize("password", ["secret", ""])
def test_encrypted_pdf(password: str) -> None:
    assert "зашифрован" in _error("a.pdf", _pdf("text", password=password))


@pytest.mark.parametrize("filename", ["a.doc", "a.png", "без расширения"])
def test_other_format(filename: str) -> None:
    assert ".docx" in _error(filename, b"data")


@pytest.mark.parametrize("filename", ["a.pdf", "a.docx"])
def test_broken_file(filename: str) -> None:
    assert "повреждён" in _error(filename, b"not a real file")


def test_zip_that_is_not_docx() -> None:
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("readme.txt", "text")

    assert "повреждён" in _error("a.docx", buffer.getvalue())


def test_binary_named_txt() -> None:
    assert "не текстовый" in _error("a.txt", b"\x00\x01\x02")


def test_password_protected_docx() -> None:
    data = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 100

    assert "паролем" in _error("a.docx", data)


@pytest.mark.parametrize(
    ("name", "size"), [("word/document.xml", 21), ("word/media/image.png", 51)]
)
def test_docx_archive_bomb(name: str, size: int) -> None:
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(name, b"0" * (size * 1024 * 1024))

    assert "распаковки" in _error("a.docx", buffer.getvalue())


def test_size_limit() -> None:
    assert "5 МБ" in _error("a.txt", b"a" * (MAX_FILE_SIZE + 1))


def test_length_limit() -> None:
    assert extract_text("a.txt", b"a" * 20_000) == "a" * 20_000
    assert "20000" in _error("a.txt", b"a" * 20_001)
    assert "20000" in _error("a.docx", _docx(lambda doc: doc.add_paragraph("a" * 20_001)))
    assert "20000" in _error("a.pdf", _pdf("a" * 20_001))


@pytest.mark.parametrize("data", [b"", b" \n "])
def test_empty_file(data: bytes) -> None:
    assert _error("a.txt", data)
