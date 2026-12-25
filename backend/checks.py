"""Checks an answer against its sources with plain code, so the AI cannot talk its way past."""

import re
import unicodedata

MIN_QUOTE_WORDS = 2

_UNITS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen \
fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_WORDS = {word: i for i, word in enumerate(_UNITS)} | {w: 20 + 10 * i for i, w in enumerate(_TENS)}
_WORDS["hundred"] = 100

_SPAN = r"(?:(?:working|business)[\s-]+)?(?:minute|min|hour|hr|day|week|month|year)s?\b"
_MONEY_WORDS = r"(?:dollars?|usd|euros?|eur|pounds?|gbp)\b"
_PERCENT = r"(?:%|per\s?cent\b)"
_NUMBER = r"\d+(?:,\d{3})*(?:\.\d+)?"

# Most specific first, so "$45" is read as a price and not only as the number 45.
_FACTS = re.compile(
    rf"""
    (?P<time>(?<!\w)(?P<hour>\d{{1,2}})(?::(?P<minute>\d\d))?\s*(?P<half>[ap])\.?m\b)
    | (?P<clock>(?<!\w)\d{{1,2}}:\d\d\b)
    | (?P<sign>[$£€])\s*(?P<price>{_NUMBER})
    | (?P<amount>(?<!\w){_NUMBER})
      (?: \s*(?P<percent>{_PERCENT})
        | [\s-]*(?P<currency>{_MONEY_WORDS})
        | [\s-]*(?P<span>{_SPAN})(?![\s-]*(?:old|of\sage|(?:and|or)\s(?:older|over|above)))
      )?
    """,
    re.VERBOSE | re.IGNORECASE,
)
_WEEKDAYS = re.compile(
    r"\b(mon|tue|wed|thu|fri|sat|sun)(?:day|sday|nesday|rsday|urday)s?\b"
    r"|\b(Mon|Tue|Tues|Wed|Thu|Thur|Thurs|Fri|Sat|Sun)\b",
    re.IGNORECASE,
)
# Capitals only, because "may" and "march" are also ordinary words.
_MONTHS = re.compile(
    r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
    r"(?:uary|ruary|ch|il|e|y|ust|t|tember|ober|ember)?\b"
)


def unsupported_facts(answer: str, passages: list[str]) -> set[str]:
    """Return the prices, percentages, dates, times and numbers that no passage contains."""
    supported = set()
    for passage in passages:
        for fact, looser in _facts(passage):
            supported |= {fact, *looser}
    return {fact for fact, _ in _facts(answer)} - supported


def is_quoted(quote: str, passage: str) -> bool:
    """Whether the passage contains the quoted words. Spacing, case and table marks may differ."""
    words = _plain(quote)
    return len(words.split()) >= MIN_QUOTE_WORDS and f" {words} " in f" {_plain(passage)} "


def _plain(text: str) -> str:
    text = _tidy(text).lower()
    text = re.sub(r"[|*_#`\"]|-{2,}", " ", text)
    text = re.sub(r"[.,;:!?]+(?=\s|$)", " ", text)  # but not inside 6:30 or $1.50
    return " ".join(text.split())


def _tidy(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = re.sub("[\u2018\u2019]", "'", re.sub("[\u201c\u201d]", '"', text))
    return re.sub("[\u2010-\u2015]", "-", text)


def _facts(text: str) -> list[tuple[str, set[str]]]:
    """Return each fact, with the less exact ways in which an answer may repeat it."""
    text = _numbers_as_digits(re.sub(r"(?m)^\s*\d+[.)]\s", "", _tidy(text)))
    found = []
    for match in _FACTS.finditer(text):
        part = match.groupdict()
        if part["time"]:
            clock = f"{int(part['hour'])}:{part['minute'] or '00'}"
            found.append((f"{clock} {part['half'].lower()}m", {clock, str(int(part["hour"]))}))
        elif part["clock"]:
            hour, minute = part["clock"].split(":")
            found.append((f"{int(hour)}:{minute}", {str(int(hour))}))
        elif part["price"]:
            number = _number(part["price"])
            found.append((part["sign"] + number, {number}))
        else:
            number = _number(part["amount"])
            found.append((_with_unit(number, part), {number}))
    for match in _WEEKDAYS.finditer(text):
        found.append(((match[1] or match[2])[:3].lower(), set()))
    for match in _MONTHS.finditer(text):
        found.append((match[1].lower(), set()))
    return found


def _with_unit(number: str, part: dict) -> str:
    if part["percent"]:
        return number + "%"
    if part["currency"]:
        first = part["currency"].lower()[0]
        return {"e": "€", "p": "£", "g": "£"}.get(first, "$") + number
    if part["span"]:
        unit = re.sub(r"[\s-]+", " ", part["span"].lower()).replace("business", "working")
        unit = re.sub(r"\bmin(s?)$", r"minute\1", re.sub(r"\bhr(s?)$", r"hour\1", unit))
        return f"{number} {unit.removesuffix('s')}"
    return number


def _number(text: str) -> str:
    return f"{float(text.replace(',', '')):.2f}".rstrip("0").rstrip(".")


def _numbers_as_digits(text: str) -> str:
    text = re.sub(r"\bnoon\b|\bmidday\b", "12:00 pm", text, flags=re.IGNORECASE)
    text = re.sub(r"\bmidnight\b", "12:00 am", text, flags=re.IGNORECASE)
    text = re.sub(
        rf"\b({'|'.join(_TENS)})[\s-]({'|'.join(_UNITS[1:10])})\b",
        lambda m: str(_WORDS[m[1].lower()] + _WORDS[m[2].lower()]),
        text,
        flags=re.IGNORECASE,
    )
    # "One" is usually not a number ("one-to-one", "one of our tutors") unless a unit follows.
    unit = rf"[\s-]*(?:{_PERCENT}|{_MONEY_WORDS}|{_SPAN})"
    text = re.sub(rf"\b(?:one|an?)(?=\s+hundred\b)\s+", "", text, flags=re.IGNORECASE)
    text = re.sub(rf"\bone(?={unit})", "1", text, flags=re.IGNORECASE)
    others = "|".join(word for word in _WORDS if word != "one")
    return re.sub(
        rf"\b({others})\b", lambda m: str(_WORDS[m[1].lower()]), text, flags=re.IGNORECASE
    )
