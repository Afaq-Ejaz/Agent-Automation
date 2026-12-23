import io

import docx
import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from documents import DocumentError, read_document, split_document


def make_pdf(text):
    writer = PdfWriter()
    page = writer.add_blank_page(300, 300)
    if text:
        font = {"/Type": "/Font", "/Subtype": "/Type1", "/BaseFont": "/Helvetica"}
        font = DictionaryObject({NameObject(k): NameObject(v) for k, v in font.items()})
        fonts = DictionaryObject({NameObject("/F1"): font})
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): fonts})
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 20 200 Td ({text}) Tj ET".encode())
        page[NameObject("/Contents")] = stream
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def test_markdown_is_split_by_heading_and_keeps_its_title():
    text = "# Fees\n\nIn dollars.\n\n## Lessons\n\nA lesson is $45.\n\n## Payment\n\nNo cash."
    title, passages = split_document("fees.md", text)
    assert title == "Fees"
    assert [(p.heading, p.text) for p in passages] == [
        ("Fees", "In dollars."),
        ("Lessons", "A lesson is $45."),
        ("Payment", "No cash."),
    ]


def test_document_without_headings_uses_its_file_name():
    title, passages = split_document("opening-hours.pdf", "Open from 10 to 6.")
    assert title == "opening hours"
    assert passages[0].text == "Open from 10 to 6."


def test_long_section_is_split_without_losing_or_cutting_words():
    words = [f"word{i}" for i in range(900)]
    text = "# T\n\n" + " ".join(words[:300]) + "\n\n" + " ".join(words[300:])
    _, passages = split_document("t.md", text, max_chars=500)
    assert all(len(p.text) <= 500 for p in passages)
    assert " ".join(p.text for p in passages).split() == words


def test_word_headings_and_table_prices_are_read_in_order(tmp_path):
    document = docx.Document()
    document.add_heading("Fees", 1)
    document.add_paragraph("Before the table.")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "Lesson", "$45"
    document.add_heading("Payment", 2)
    document.add_paragraph("No cash.")
    path = tmp_path / "fees.docx"
    document.save(path)

    title, passages = split_document(path.name, read_document(path.name, path.read_bytes()))
    assert title == "Fees"
    assert passages[0].text == "Before the table.\n\n| Lesson | $45 |"
    assert (passages[1].heading, passages[1].text) == ("Payment", "No cash.")


def test_pdf_text_is_read():
    assert "Open from 10 to 6" in read_document("hours.pdf", make_pdf("Open from 10 to 6"))


@pytest.mark.parametrize(
    "name, data",
    [
        ("broken.pdf", b"not a pdf"),
        ("broken.docx", b"not a word file"),
        ("empty.md", b"  \n "),
        ("photo.png", b"\x89PNG"),
        ("binary.md", b"\xff\xfe\x00bad"),
    ],
)
def test_unusable_file_gives_a_clear_error(name, data):
    with pytest.raises(DocumentError, match=name):
        read_document(name, data)


def test_scanned_pdf_says_that_it_has_no_text():
    with pytest.raises(DocumentError, match="scan.pdf: no text found"):
        read_document("scan.pdf", make_pdf(""))
