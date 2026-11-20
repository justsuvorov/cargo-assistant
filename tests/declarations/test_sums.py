from decimal import Decimal

from hamcrest import assert_that, empty, equal_to

from app.declarations.sums import Currency, Phrased, Quoted, Sum
from app.domain.money import Amount


def test_currency_words_are_turned_into_iso_codes() -> None:
    assert_that(
        tuple(
            Currency(word).code()
            for word in (
                "рублей",
                "долларов США",
                "евро",
                "китайских юаней",
                "фунтов стерлингов",
                "швейцарский франк",
                "белорусских рублей",
            )
        ),
        equal_to(("RUB", "USD", "EUR", "CNY", "GBP", "CHF", "BYN")),
        "Currency words are not turned into ISO 4217 codes",
    )


def test_english_currency_words_and_iso_codes_are_known() -> None:
    assert_that(
        tuple(Currency(word).code() for word in ("Chinese yuan", "usd", "Euro", "Pounds")),
        equal_to(("CNY", "USD", "EUR", "GBP")),
        "English currency words and ISO codes are not known",
    )


def test_unknown_currency_has_an_empty_code() -> None:
    assert_that(
        Currency("бананов").code(), equal_to(""), "Unknown currency does not stay without a code"
    )


def test_sum_with_spaces_and_currency_becomes_an_amount() -> None:
    assert_that(
        Sum("252 000", "китайских юаней").amounts()[0].text(),
        equal_to(Amount(Decimal(252000), "CNY").text()),
        "Sum with spaces is not read as an amount in the currency",
    )


def test_sum_with_a_comma_fraction_is_read_exactly() -> None:
    assert_that(
        Sum("1 234 567,89", "рублей").amounts()[0].text(),
        equal_to(Amount(Decimal("1234567.89"), "RUB").text()),
        "Sum with a comma fraction is not read exactly",
    )


def test_sum_with_points_for_thousands_and_comma_for_fraction() -> None:
    assert_that(
        Sum("1.234.567,5", "евро").amounts()[0].text(),
        equal_to(Amount(Decimal("1234567.5"), "EUR").text()),
        "Sum with points for thousands is not read as a number",
    )


def test_sum_with_a_point_fraction_is_read_exactly() -> None:
    assert_that(
        Sum("11155860.81", "рублей").amounts()[0].text(),
        equal_to(Amount(Decimal("11155860.81"), "RUB").text()),
        "Sum with a point fraction is not read exactly",
    )


def test_sum_without_a_known_currency_is_unreadable() -> None:
    assert_that(
        Sum("100", "").amounts(),
        empty(),
        "Sum without a currency is read although the currency is not written",
    )


def test_sum_with_words_instead_of_a_number_is_unreadable() -> None:
    assert_that(
        Sum("согласно полису", "рублей").amounts(),
        empty(),
        "Sum written in words is not refused",
    )


def _texts(text: str) -> tuple[str, ...]:
    return tuple(amount.text() for amount in Quoted(text).amounts())


def test_sums_are_found_in_a_russian_free_text() -> None:
    assert_that(
        tuple(
            _texts(text)
            for text in (
                "Страховая премия - 6968,37 рублей",
                "Премия 138,6 китайских юаней, груз с сопровождением",
            )
        ),
        equal_to(
            ((Amount(Decimal("6968.37"), "RUB").text(),), (Amount(Decimal("138.6"), "CNY").text(),))
        ),
        "Quoted does not find the sums in a Russian text",
    )


def test_sums_are_found_in_an_english_free_text() -> None:
    assert_that(
        tuple(
            _texts(text)
            for text in ("Premium 120.50 USD", "Premium: USD 1 200.50", "Premium 99 euro, net")
        ),
        equal_to(
            (
                (Amount(Decimal("120.50"), "USD").text(),),
                (Amount(Decimal("1200.50"), "USD").text(),),
                (Amount(Decimal("99"), "EUR").text(),),
            )
        ),
        "Quoted does not find the sums in an English text",
    )


def test_numbers_without_a_currency_are_not_sums() -> None:
    assert_that(
        _texts("Договор 12.05.2026, 3 места, ставка 0,05%, 7 процентов"),
        equal_to(()),
        "Quoted does not leave numbers without a currency out of the sums",
    )


def test_every_sum_of_a_text_is_found_in_its_order() -> None:
    assert_that(
        _texts("Премия 10 рублей, франшиза 5 USD"),
        equal_to((Amount(Decimal(10), "RUB").text(), Amount(Decimal(5), "USD").text())),
        "Quoted does not find every sum of a text in its order",
    )


def test_currency_symbols_name_the_currency() -> None:
    assert_that(
        _texts("Премия $50 и 70 €"),
        equal_to((Amount(Decimal(50), "USD").text(), Amount(Decimal(70), "EUR").text())),
        "Quoted does not read currency symbols",
    )


def test_phrased_takes_only_the_sums_after_a_word_in_their_own_phrase() -> None:
    assert_that(
        tuple(
            amount.text()
            for amount in Phrased(("премия", "SP")).amounts(
                "Франшиза 5 USD; Страховой премии 10 рублей, лимит 7 евро. SP 3 EUR"
            )
        ),
        equal_to(("10,00 RUB", "3,00 EUR")),
        "Phrased does not take only the sums after a word in their own phrase",
    )
