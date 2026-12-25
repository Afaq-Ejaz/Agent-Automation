import pytest

from checks import is_quoted, unsupported_facts

PASSAGE = """A one-to-one lesson lasts 60 minutes and costs $45. Learners are aged 18 and over.
Refunds arrive within 10 working days. Two people each get 10% off.
| Business English | Tuesday | 6:30 pm to 8:00 pm |
Courses start in January. The office opens at 10:00 am. A pack costs $1,400."""


@pytest.mark.parametrize(
    "answer",
    [
        "It costs $45 for 60 minutes.",
        "It costs 45 dollars for a 60-minute lesson.",
        "It costs $45.00.",
        "You must be 18 years or older.",
        "You each get 10 percent off if two people enrol.",
        "It is on Tuesdays, 6:30-8:00 PM.",
        "We open at 10 a.m.",
        "Refunds take up to ten working days.",
        "Courses start in January. You may join then.",
        "A pack costs $1400.",
        "Yes, we offer one-to-one lessons.",
    ],
)
def test_facts_found_in_the_passage_are_accepted(answer):
    assert unsupported_facts(answer, [PASSAGE]) == set()


@pytest.mark.parametrize(
    "answer, invented",
    [
        ("It costs $40.", "$40"),
        ("It costs $60.", "$60"),  # 60 is there, but as minutes
        ("You get 50% off.", "50%"),
        ("You get fifty percent off.", "50%"),
        ("It costs 45 euros.", "€45"),
        ("Refunds take 10 days.", "10 day"),  # not the same as working days
        ("You have one week.", "1 week"),
        ("It is on Wednesday.", "wed"),
        ("It starts at 6:30 am.", "6:30 am"),
        ("It starts at 7 pm.", "7:00 pm"),
        ("Courses start in March.", "mar"),
        ("There are 12 of them.", "12"),
        ("We are open at noon.", "12:00 pm"),
        ("It costs twenty-five dollars.", "$25"),
    ],
)
def test_invented_facts_are_found(answer, invented):
    assert unsupported_facts(answer, [PASSAGE]) == {invented}


def test_quote_may_differ_only_in_spacing_case_and_marks():
    assert is_quoted("a one-to-one lesson  lasts 60 minutes", PASSAGE)
    assert is_quoted("18 and over. Refunds arrive", PASSAGE)  # crosses a line break
    assert is_quoted("lasts 60 minutes and costs $45", PASSAGE)  # a full stop follows it
    assert is_quoted("costs $45", PASSAGE)
    assert not is_quoted("lasts 60 minutes and costs $4", PASSAGE)
    assert is_quoted("Business English | Tuesday | 6:30 pm", PASSAGE)
    assert is_quoted("Business English Tuesday 6:30 pm", PASSAGE)


@pytest.mark.parametrize("quote", ["A lesson costs $40", "", "$45", "the", "| | |"])
def test_changed_or_tiny_quotes_are_rejected(quote):
    assert not is_quoted(quote, PASSAGE)
