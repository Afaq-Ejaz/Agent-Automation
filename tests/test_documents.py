import io

import docx
import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from documents import DocumentError, read_document, split_document


def make_pdf(*pages):
    """Each page is plain text, or a list of (text, size, font) lines."""
    writer = PdfWriter()
    fonts = DictionaryObject()
    for name, base in (("/Plain", "/Helvetica"), ("/Bold", "/Helvetica-Bold")):
        font = {"/Type": "/Font", "/Subtype": "/Type1", "/BaseFont": base}
        fonts[NameObject(name)] = DictionaryObject(
            {NameObject(k): NameObject(v) for k, v in font.items()}
        )
    for lines in pages:
        page = writer.add_blank_page(600, 600)
        if isinstance(lines, str):
            lines = [(lines, 12, "/Plain")] if lines else []
        if lines:
            page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): fonts})
            stream = DecodedStreamObject()
            shown = [f"{font} {size} Tf 0 -40 Td ({text}) Tj" for text, size, font in lines]
            stream.set_data(f"BT 20 580 Td {' '.join(shown)} ET".encode())
            page[NameObject("/Contents")] = stream
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def split_pdf(*pages):
    _, passages = split_document("policies.pdf", read_document("policies.pdf", make_pdf(*pages)))
    return [(p.heading, p.text) for p in passages]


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


def test_heading_keeps_the_headings_above_it():
    text = "# Refunds\n\n## Groups\n\n### Late\n\n50%.\n\n## Packs\n\n### Late\n\nNone."
    _, passages = split_document("refunds.md", text)
    assert [(p.heading, p.text) for p in passages] == [
        ("Groups > Late", "50%."),
        ("Packs > Late", "None."),
    ]


@pytest.mark.parametrize("ruler", ["", "|---|---|\n"])
def test_every_part_of_a_long_table_repeats_the_column_names(ruler):
    header = "| Class | Price |\n" + ruler
    rows = [f"| Class {i} | ${i} |" for i in range(100)]
    text = "# Prices\n\nPer person.\n" + header + "\n".join(rows) + "\n\nNo cash."
    _, passages = split_document("prices.md", text, max_chars=300)
    tables = [p.text for p in passages if "| Class " in p.text]
    assert len(tables) > 2
    assert all(header in t for t in tables)
    assert all(len(p.text) <= 300 for p in passages)
    lines = "\n".join(p.text for p in passages).split("\n")
    assert [line for line in lines if line in rows] == rows
    assert "Per person." in passages[0].text and "No cash." in passages[-1].text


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


def test_pdf_headings_are_found_by_size_or_bold():
    page = [
        ("Policies", 24, "/Bold"),
        ("Refunds", 18, "/Plain"),
        ("Full refund in the first 7 days.", 12, "/Plain"),
        ("How to ask", 12, "/Bold"),
        ("Email the office with your booking number.", 12, "/Plain"),
        ("Fees", 18, "/Plain"),
        ("A lesson is $45.", 12, "/Plain"),
    ]
    assert split_pdf(page) == [
        ("Refunds", "Full refund in the first 7 days."),
        ("Refunds > How to ask", "Email the office with your booking number."),
        ("Fees", "A lesson is $45."),
    ]


def test_pdf_line_that_looks_like_a_heading_is_never_lost():
    page = [
        ("Payment", 18, "/Plain"),
        ("Pay two days before the first lesson.", 12, "/Plain"),
        ("We do not accept cash", 12, "/Bold"),
        ("Fees", 18, "/Plain"),
        ("A lesson lasts an hour and costs $45.", 12, "/Plain"),
        ("Prices end in June", 12, "/Bold"),
    ]
    assert split_pdf(page) == [
        ("Payment", "Pay two days before the first lesson.\nWe do not accept cash"),
        ("Fees", "A lesson lasts an hour and costs $45.\nPrices end in June"),
    ]


def test_pdf_page_header_does_not_start_a_new_section():
    header = ("Larkfield Academy", 12, "/Bold")
    first = [header, ("Refunds", 18, "/Plain"), ("Full refund in the first 7 days.", 12, "/Plain")]
    second = [header, ("After that we refund half.", 12, "/Plain")]
    headings = {heading for heading, text in split_pdf(first, second) if "refund" in text}
    assert headings == {"Refunds"}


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
