import re
from decimal import Decimal
from typing import Final, Protocol, final

from app.domain.money import Amount, Money

_CURRENCIES = (
    ("BYN", ("белорус", "belarus")),
    ("KZT", ("тенге", "tenge")),
    ("UAH", ("гривн", "hryvn")),
    ("RUB", ("руб", "rouble", "ruble", "₽")),
    ("USD", ("доллар", "dollar", "$")),
    ("EUR", ("евро", "euro", "€")),
    ("CNY", ("юан", "yuan", "renminbi")),
    ("GBP", ("фунт", "pound", "£")),
    ("CHF", ("франк", "franc")),
    ("JPY", ("иен", "йен", "yen")),
    ("AED", ("дирхам", "dirham")),
    ("TRY", ("лир", "lira")),
    ("INR", ("рупи", "rupee")),
)

_NUMBER = r"(?<![\d.,])(?:\d{1,3}(?:[ \xa0]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)"
_QUOTED = re.compile(
    r"(?:(?P<before>[$€£₽]|(?<![A-Za-z])[A-Za-z]{3}(?![A-Za-z]))[ \xa0]?)?"
    rf"(?P<number>{_NUMBER})"
    r"(?:[ \xa0]?(?P<after>[$€£₽]|[^\W\d_]+(?:[ \xa0]+[^\W\d_]+)?))?"
)

_PHRASES = r"[;\n]|,\s|\.\s"
_SHORT = 3


class Tender(Protocol):
    """Currency named in a text, as an ISO 4217 code that is empty if the text names none."""

    def code(self) -> str: ...


class Cash(Protocol):
    """Sums that a pair of texts, the number and its currency, state together."""

    def amounts(self) -> tuple[Money, ...]: ...


@final
class Currency:
    """Currency named by an ISO code or by a word such as рублей, евро or китайских юаней."""

    __slots__ = ("_text",)

    def __init__(self, text: str) -> None:
        self._text: Final = text

    def code(self) -> str:
        lowered = self._text.casefold()
        return next(
            (
                code
                for code, stems in _CURRENCIES
                if re.search(rf"(?<![a-z]){code.lower()}(?![a-z])", lowered)
                or any(stem in lowered for stem in stems)
            ),
            "",
        )


@final
class Sum:
    """Amount written as a number with spaces, a comma or a point, next to a currency text."""

    __slots__ = ("_currency", "_value")

    def __init__(self, value: str, currency: str) -> None:
        self._value: Final = value
        self._currency: Final = currency

    def amounts(self) -> tuple[Money, ...]:
        code = Currency(self._currency).code()
        return tuple(Amount(number, code) for number in self._numbers() if code)

    def _numbers(self) -> tuple[Decimal, ...]:
        # @todo #2:30min Уточнить, как читать «1,234»: тысячи или дробь, сейчас дробь
        text = re.sub(r"\s", "", self._value)
        last = max(text.rfind(","), text.rfind("."))
        both = "," in text and "." in text
        single = len(re.findall(r"[.,]", text)) == 1
        cut = last if both or single else len(text)
        whole = re.sub(r"[.,]", "", text[:cut])
        fraction = text[cut + 1 :]
        if re.fullmatch(r"\d+", whole) and re.fullmatch(r"\d*", fraction):
            return (Decimal(f"{whole}.{fraction}" if fraction else whole),)
        return ()


@final
class Quoted:
    """Sums stated in a free text: a number next to a currency word, a code or a symbol.

    The currency follows the number by up to two words, such as «138,6 китайских юаней», or
    stands right before it, such as «USD 120.50» or «$50»; a number with no currency is not a sum.
    """

    __slots__ = ("_text",)

    def __init__(self, text: str) -> None:
        self._text: Final = text

    def amounts(self) -> tuple[Money, ...]:
        return tuple(
            amount
            for found in _QUOTED.finditer(self._text)
            for amount in Sum(found["number"], self._currency(found)).amounts()
        )

    def _currency(self, found: re.Match[str]) -> str:
        return next(
            (
                word
                for word in (found["before"] or "", found["after"] or "")
                if Currency(word).code()
            ),
            "",
        )


@final
class Phrased:
    """Sums of a text that stand after one of the words of a card in their own phrase.

    A phrase ends at a semicolon, a line break, or a comma or point followed by a space. A
    word names a phrase if its stem, the word without its last letter, starts a word of the
    phrase, case ignored; a word of up to three letters, such as an abbreviation, must be a
    whole word.
    """

    __slots__ = ("_words",)

    def __init__(self, words: tuple[str, ...]) -> None:
        self._words: Final = words

    def amounts(self, text: str) -> tuple[Money, ...]:
        return tuple(
            amount
            for phrase in re.split(_PHRASES, text)
            for amount in Quoted(phrase[self._start(phrase) :]).amounts()
            if self._named(phrase)
        )

    def _named(self, phrase: str) -> bool:
        return self._start(phrase) < len(phrase)

    def _start(self, phrase: str) -> int:
        return min(
            (
                found.start()
                for word in self._words
                for found in re.finditer(self._pattern(word), phrase, re.IGNORECASE)
            ),
            default=len(phrase),
        )

    def _pattern(self, word: str) -> str:
        if len(word) <= _SHORT:
            return rf"(?<!\w){re.escape(word)}(?!\w)"
        return rf"(?<!\w){re.escape(word[:-1])}"
